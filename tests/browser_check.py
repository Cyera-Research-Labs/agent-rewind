"""Optional local UI verification. Requires Playwright in the developer environment."""
from pathlib import Path
import argparse
import math
import re
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import rewind
from scripts.browser_tools import launch_options
from scripts.preview_profiles import build as build_profile_preview


def seek(page, position):
    # Range inputs canonicalize decimals, so "2.50" becomes "2.5".
    value = f"{round(position, 2):g}"
    timeline = page.locator("#timeline")
    # The rail ends where the pack opens (max = recapAt); a seek past it is a
    # drag to the end of the rail, which the page maps to the end of the replay.
    if position >= float(timeline.evaluate("el=>el.max")) or float(value) > float(timeline.evaluate("el=>el.max")):
        timeline.evaluate("el=>{el.value=el.max;el.dispatchEvent(new Event('input',{bubbles:true}));}")
    elif timeline.is_visible():
        timeline.fill(value)
    else:
        # The summary page hides the timeline; drive the same input handler directly.
        timeline.evaluate("(el,v)=>{el.value=v;el.dispatchEvent(new Event('input',{bubbles:true}));}", value)


def skip_map(page):
    """Playing into the end opens the access map first; Skip goes on to the pack."""
    if page.evaluate("window.rewindPlayback().map"):
        assert page.locator("#map").is_visible()
        page.locator("#map-skip, #map-next").locator("visible=true").first.click()
        assert not page.evaluate("window.rewindPlayback().map")


def close_share_if_open(page):
    """A played run ends with Share My Card open; close it to reach the card page."""
    if page.locator("#share-dialog").evaluate("d=>d.open"):
        page.keyboard.press("Escape")
        assert not page.locator("#share-dialog").evaluate("d=>d.open")


def skip_story(page):
    """Playing into the end opens the map, then the pack; Skip and
    Escape go on to the card page."""
    skip_map(page)
    if page.evaluate("window.rewindPlayback().story"):
        assert page.locator("#story").is_visible()
        page.keyboard.press("Escape")
        assert not page.evaluate("window.rewindPlayback().story")


def restart(page):
    """Restart with whichever control is on screen: the transport's restart
    during the replay, or Watch again on the summary page."""
    skip_story(page)
    close_share_if_open(page)
    if page.locator("#restart").is_visible():
        page.locator("#restart").click()
    else:
        assert page.locator("#again").is_visible(), "no visible way to restart"
        page.locator("#again").click()


def wait_ready(page):
    """The loading veil lifts once fonts and the first frame are ready."""
    for _ in range(100):
        if page.evaluate("document.body.classList.contains('ready')"):
            break
        page.wait_for_timeout(50)
    assert page.evaluate("document.body.classList.contains('ready')"), "the page never became ready"
    page.wait_for_timeout(320)


def open_share(page):
    """Share My Card opens the share card in a modal pop-up."""
    page.locator("#open-share").click()
    assert page.locator("#share-dialog").evaluate("d=>d.open&&d.matches(':modal')"), "Share My Card opens a modal pop-up"


def close_share(page):
    page.locator("#close-share").click()
    assert not page.locator("#share-dialog").evaluate("d=>d.open"), "Close shuts the share pop-up"


# The card page's details tabs, in order (Access first, no Identities tab).
TABS = ("recap-access-title", "recap-models-toggle", "level-toggle", "storage-toggle")


def as_you_line(n):
    """How many agents and sub-agents acted as you on this computer."""
    return f"{n:,} {'agent or sub-agent' if n == 1 else 'agents and sub-agents'} acted as you on this computer."


# On-screen names of export labels (replay.js SHOWN_NAME).
SHOWN_NAME = {"Agents": "Other agents", "Other connectors": "Other Claude connectors",
              "Other MCP tools": "Other tools", "Browser": "Browser control"}


def tab_state(page):
    return page.evaluate("""() => [...document.querySelectorAll('#finale-tabs > *')].map(t=>{
        const p=document.getElementById(t.getAttribute('aria-controls'));
        return {id:t.id,role:t.getAttribute('role'),shown:!t.hidden&&t.getClientRects().length>0,
          selected:t.getAttribute('aria-selected'),tabindex:t.tabIndex,panel:p&&p.id,
          panelRole:p&&p.getAttribute('role'),labelledby:p&&p.getAttribute('aria-labelledby'),
          panelShown:!!p&&!p.hidden&&p.getClientRects().length>0};})""")


def assert_tab(page, selected):
    """Exactly one tab is selected, it is the list's one tab stop, and only its panel shows."""
    state = tab_state(page)
    assert [t["id"] for t in state] == list(TABS), state
    for t in state:
        on = t["id"] == selected
        assert t["role"] == "tab" and t["panelRole"] == "tabpanel" and t["labelledby"] == t["id"], t
        assert t["selected"] == ("true" if on else "false"), (selected, t)
        assert t["tabindex"] == (0 if on else -1), (selected, t)
        assert t["panelShown"] == on, (selected, t)
    assert any(t["id"] == selected and t["shown"] for t in state), (selected, "the selected tab is on screen")
    return state


# Readable type: visible text under 14 px, by element.
SMALL_TEXT = """sel => [...document.querySelectorAll(sel)].filter(el=>{
    if(!el.getClientRects().length||!el.childNodes.length||getComputedStyle(el).visibility==='hidden')return false;
    const own=[...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim());
    return own&&parseFloat(getComputedStyle(el).fontSize)<14;}).map(el=>(el.id||el.className||el.tagName)+' '+getComputedStyle(el).fontSize)"""


# The pack: every card sits whole between the top bar and the nav, inside the
# screen, with every visible part of its face inside the face, and the "Your card" tag
# never over the persona name.
STORY_FIT = """() => {
  const stage=document.getElementById('story-stage').getBoundingClientRect(),nav=document.querySelector('.story-nav').getBoundingClientRect();
  const bad=[];
  for(const card of document.querySelectorAll('#pack-cards .pcard')){
    const c=card.getBoundingClientRect(),face=card.querySelector('.pcard-face').getBoundingClientRect();
    if(c.top<stage.top-1||c.bottom>nav.top+1||c.left<-.5||c.right>innerWidth+.5)bad.push(card.dataset.card+' card');
    for(const n of card.querySelectorAll('.pcard-face *')){
      if(!n.getClientRects().length||n.closest('.sr-only')||getComputedStyle(n).visibility==='hidden')continue;
      const r=n.getBoundingClientRect();
      if(r.top<face.top-1||r.bottom>face.bottom+1||r.left<face.left-1||r.right>face.right+1)bad.push(card.dataset.card+' '+(n.id||n.className||n.tagName));
    }
  }
  // The "Your card" pill sits on the Black panel under the photo, never over the name.
  const rare=document.querySelector('.pcard-rare').getBoundingClientRect(),em=document.getElementById('story-persona-name');
  if(em.getClientRects().length){const rg=document.createRange();rg.selectNodeContents(em);
    for(const e of rg.getClientRects())
      if(rare.left<e.right&&e.left<rare.right&&rare.top<e.bottom&&e.top<rare.bottom){bad.push('the "Your card" tag covers the name');break;}}
  return {bad,sw:document.documentElement.scrollWidth,iw:innerWidth};}"""


def pack_cards(page):
    return page.evaluate("""() => [...document.querySelectorAll('#pack-cards > li')].map(c=>{const r=c.getBoundingClientRect();
        return {card:c.dataset.card,cls:c.className,hidden:c.getAttribute('aria-hidden'),label:c.getAttribute('aria-label'),
          flipped:c.classList.contains('flipped'),holo:c.classList.contains('holo'),x:r.x,y:r.y,w:r.width,h:r.height};})""")


def wait_pack_open(page, limit=6000):
    """Poll until the pack is open; returns the cards in the order they flipped."""
    seen = []
    for _ in range(limit // 50):
        for card in page.evaluate("[...document.querySelectorAll('#pack-cards .pcard.flipped')].map(c=>c.dataset.card)"):
            if card not in seen:
                seen.append(card)
        if page.evaluate("window.rewindStory().state") == "open":
            break
        page.wait_for_timeout(50)
    assert page.evaluate("window.rewindStory().state") == "open", "the pack opens by itself"
    # The last card flips in the same moment the pack opens, so read the cards once more.
    for card in page.evaluate("[...document.querySelectorAll('#pack-cards .pcard.flipped')].map(c=>c.dataset.card)"):
        if card not in seen:
            seen.append(card)
    return seen


def plural(n, one, many):
    return f"{n:,} {one if n == 1 else many}"


def story_labels(page, data):
    """What each flipped card's label must say: the export's numbers and the rules'
    personality. The wording around them is design copy and is not pinned."""
    persona = page.evaluate("RewindProfile.persona(JSON.parse(document.getElementById('rewind-data').textContent))")
    reasons = page.evaluate("RewindProfile.reasons(JSON.parse(document.getElementById('rewind-data').textContent))")
    systems = data["identities"]["systemCount"]
    agents = sum(1 for s in data["sessions"] if s.get("role") != "subagent")
    subs = sum(1 for s in data["sessions"] if s.get("role") == "subagent")
    tokens = sum((e.get("input") or 0) + (e.get("output") or 0) + (e.get("cacheRead") or 0) + (e.get("cacheWrite") or 0)
                 for s in data["sessions"] for e in s["events"] if e.get("kind") == "usage")
    return persona, reasons, {
        "crew": [plural(agents, "agent", "agents") + " started", plural(subs, "sub-agent", "sub-agents") + " started"]
                + ([plural(tokens, "AI token", "AI tokens")] if tokens else []),
        "access": [plural(systems, "system", "systems")],
        "persona": [persona["name"], persona["tagline"]] + ([persona["proof"]] if persona.get("proof") else []),
    }


def says(label, facts):
    return bool(label) and all(fact in label for fact in facts)


def check_timeline_labels(page):
    overlaps = page.evaluate("""() => {
      const labels=[...document.querySelectorAll('.beat-mark.passed:not(.no-label) b')]
        .filter(el=>getComputedStyle(el).visibility!=='hidden');
      const date=document.getElementById('timeline-label').getBoundingClientRect();
      const bad=[];
      for(let i=0;i<labels.length;i++){
        const a=labels[i].getBoundingClientRect();
        if(a.left<date.right&&a.right>date.left&&a.top<date.bottom+4&&a.bottom>date.top-4)
          bad.push('date overlaps '+labels[i].textContent);
        for(let j=i+1;j<labels.length;j++){
          const b=labels[j].getBoundingClientRect();
          if(a.left<b.right+10&&a.right>b.left-10&&a.top<b.bottom&&a.bottom>b.top)
            bad.push(labels[i].textContent+' crowds '+labels[j].textContent);
        }
      }
      return bad;
    }""")
    assert not overlaps, overlaps


def check_start_to_band(browser, file):
    """Play goes straight from the landing to the opening band. No
    frame after Play shows the bare map, the access map, the pack, the card page or
    the share card before the replay reaches its end; checked on the demo and on a
    months-long history that starts with a timing-only session."""
    data = rewind.demo_data()
    early = data["start"] - 150 * 86400
    data["sessions"].insert(0, {"id": "invented-older", "harness": "claude", "label": "Older", "start": early, "end": early,
                                "coverage": "timing-only", "events": [{"at": early, "kind": "activity", "model": "Unknown model"}]})
    long_ = ROOT / "out/browser-start-long.html"
    rewind.write_html(data, long_)
    sampler = """() => { window.__frames = []; document.addEventListener('click', e => { if (e.target.closest('#start')) {
        const t0 = performance.now(); const tick = () => { const p = window.rewindPlayback();
          window.__frames.push({t: performance.now() - t0, pos: p.position, recapAt: p.recapAt, map: p.map || !document.getElementById('map').hidden,
            story: p.story, recap: !document.getElementById('recap').classList.contains('hidden'), share: document.getElementById('share-dialog').open,
            band: p.milestoneActive && document.getElementById('milestone').classList.contains('cinematic')});
          if (performance.now() - t0 < 1500) requestAnimationFrame(tick); }; requestAnimationFrame(tick); } }, true); }"""
    for source in (file, long_):
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(source.as_uri())
            wait_ready(page)
            page.evaluate(sampler)
            page.locator("#start").click()
            page.wait_for_timeout(1700)
            frames = page.evaluate("window.__frames")
            assert len(frames) > 20, (source.stem, width, len(frames))
            for f in frames:
                assert not (f["map"] or f["story"] or f["recap"] or f["share"]) and f["pos"] < f["recapAt"], (source.stem, width, "an end-of-run screen at the start", f)
                assert f["band"], (source.stem, width, "the bare map shows before the opening band", f)
            page.close()
    print("Play goes straight from the landing to the opening band, with no map or end-of-run frame, passed")


def check_launch_preview(browser, source):
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    for width, height in ((1920, 1080), (1174, 602), (800, 450), (667, 375),
                          (390, 844), (320, 568)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(source.as_uri())
        page.evaluate("""async () => {
            await document.fonts.ready;
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        wait_ready(page)
        assert page.locator("#veil").is_hidden(), "the loading veil must lift"
        # The landing's dot rings step around on the canvas by design; everything
        # else on the landing must be fully visible and hold still.
        page.add_style_tag(content="#universe{visibility:hidden!important}")
        opening = page.screenshot()
        page.wait_for_timeout(300)
        assert page.screenshot() == opening, "launch preview must be fully visible and stable"
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), "no sideways overflow on first paint"
        # Play stays in view before any scroll or automatic Playwright adjustment.
        button = page.locator("#start").bounding_box()
        intro = page.locator("#intro").bounding_box()
        assert button["y"] >= intro["y"]
        assert button["y"] + button["height"] <= intro["y"] + intro["height"] + 1
        assert page.locator("#start").evaluate("""el => {
            const r=el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
        }""")
        # The illustration can scroll independently, without hiding Play.
        # Only ids and the logo mark: the intro's illustration is redesigned often,
        # so its inner structure is not pinned. The heading and Play must stay reachable.
        for selector in (*(s for s in (".brand",) if page.locator(s).count()),
                         "#intro h2", "#start"):
            page.locator(selector).scroll_into_view_if_needed()
            box = page.locator(selector).bounding_box()
            assert box and 0 <= box["x"] and box["x"] + box["width"] <= width
            assert 0 <= box["y"] and box["y"] + box["height"] <= height
            if selector != ".brand":
                intro = page.locator("#intro").bounding_box()
                assert box["y"] >= intro["y"] - 1
                assert box["y"] + box["height"] <= intro["y"] + intro["height"] + 1
        assert page.locator("#start").is_visible()
        page.locator("#start").click()
        assert page.evaluate("window.rewindPlayback().playing")
        assert not page.locator("#intro").is_visible()
    page.close()


def check_smoothing_and_pause(browser):
    data = {
        "version": 1, "demo": True, "start": 0, "end": 20, "issues": {}, "usageNote": "",
        "sessions": [
            {"id": "sender", "harness": "claude", "label": "Claude 001", "start": 0, "end": 20,
             "events": [{"at": 0, "kind": "activity", "model": "example"},
                        {"at": 10, "kind": "usage", "model": "example",
                         "input": 100000000, "output": 0},
                        {"at": 20, "kind": "activity", "model": "example"}]},
            {"id": "receiver", "harness": "claude", "label": "Claude 002", "start": 10, "end": 20,
             "events": [{"at": 10, "kind": "activity", "model": "example"},
                        {"at": 20, "kind": "activity", "model": "example"}]},
        ],
        "links": [{"at": 18, "from": "sender", "to": "receiver"}],
        "firstMessage": {"at": 18, "from": "sender", "to": "receiver",
                         "text": "Please check the output.", "recipient": "receiver"},
    }
    fixture = ROOT / "out/counter-pause-check.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 960})
    page.clock.install()
    page.goto(fixture.as_uri())
    # Counters ease between recorded updates while the replay runs.
    marker = page.evaluate("window.rewindSnapshot().firstMessageAt")
    usage = page.evaluate("window.rewindSnapshot().firstUsageEventAt")
    seek(page, usage - .05)
    page.locator("#play").click()
    page.clock.run_for(100)
    state = page.evaluate("window.rewindSnapshot()")
    assert not state["milestoneActive"]
    assert 0 < state["displayedTokens"] < state["tokens"]
    assert 1 < state["displayedAgents"] < 2
    values = []
    for _ in range(8):
        page.clock.run_for(16)
        values.append(page.locator("#tokens").inner_text())
    assert len(set(values)) >= 6, values
    # Reaching the milestone stops the clock and shows exact values.
    for _ in range(200):
        page.clock.run_for(100)
        state = page.evaluate("window.rewindSnapshot()")
        if state["milestoneActive"]:
            break
    assert state["milestoneActive"]
    assert state["position"] == marker
    assert state["displayedTokens"] == state["tokens"]
    assert page.locator("#milestone-text").count() == 0
    page.locator("#play").click()
    state = page.evaluate("window.rewindSnapshot()")
    assert state["displayedTokens"] == state["tokens"]
    documentation = page.locator("#milestone-context a")
    assert documentation.inner_text().strip()
    url = "https://code.claude.com/docs/en/agent-teams#messages-between-agents"
    assert documentation.get_attribute("href") == url
    assert "noreferrer" in documentation.get_attribute("rel")
    # Verify the link without making a network request from the replay.
    page.context.route("https://code.claude.com/docs/en/agent-teams",
                       lambda route: route.fulfill(content_type="text/html", body="<title>Documentation</title>"))
    with page.expect_popup() as popup:
        documentation.click()
    popup.value.wait_for_load_state()
    assert popup.value.url == url
    popup.value.close()
    page.context.unroute("https://code.claude.com/docs/en/agent-teams")
    page.clock.fast_forward(15000)
    assert page.evaluate("window.rewindSnapshot().milestoneActive"), "manual pause must stop the reading timer"
    page.locator("#play").click()
    page.clock.fast_forward(15000)
    page.clock.run_for(100)
    assert not page.evaluate("window.rewindSnapshot().milestoneActive")
    assert page.evaluate("window.rewindPlayback().position") > marker
    page.close()
    print("Counter easing, exact pause values, first-message hold and automatic continuation passed")


def check_auto_playback(browser):
    data = rewind.demo_data()
    # Add an earlier timing-only session to exercise the coverage transition.
    early = data["start"] - 30 * 86400
    data["sessions"].insert(0, {
        "id": "older", "harness": "claude", "label": "Older",
        "start": early, "end": early, "coverage": "timing-only",
        "events": [{"at": early, "kind": "activity", "model": "Unknown model"}],
    })
    fixture = ROOT / "out/browser-autoplay.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 960})
    page.clock.install()
    page.goto(fixture.as_uri())
    estimate = page.evaluate("window.rewindPlayback().estimatedPlaybackSeconds")
    page.locator("#start").click()
    seen, opened = set(), False
    for _ in range(int((estimate + 2) * 4)):
        page.clock.run_for(250)
        state = page.evaluate("window.rewindPlayback()")
        if state["milestoneActive"]:
            seen.add(page.locator("#milestone-title").inner_text())
        if state["map"] or state["story"]:
            # The map, then the story, open once, at the start of the summary,
            # and wait for the viewer.
            assert state["map"] or opened, "the map comes before the pack"
            assert abs(page.evaluate("window.rewindSnapshot().position") - state["recapAt"]) < 1e-6
            assert not opened, "the story opens once"
            opened = True
            skip_story(page)
        if state["finished"]:
            break
    assert state["finished"], state
    assert opened, "playing into the end opens the story"
    # The natural end of a played run opens Share My Card.
    assert page.locator("#share-dialog").evaluate("d=>d.open&&d.matches(':modal')"), "the end of the run opens Share My Card"
    final = page.evaluate("window.rewindSnapshot()")
    assert final["milestoneDone"]
    assert len(seen) == page.locator(".beat-mark").count()
    assert final["displayedTokens"] == final["totalTokens"]
    # The live Lime counter counts systems and ends exactly at the exported count.
    exported = page.evaluate("JSON.parse(document.getElementById('rewind-data').textContent).identities.systemCount")
    assert final["displayedSystems"] == final["totalSystems"] == final["systems"] == exported, final
    shown = page.evaluate("[document.getElementById('systems').textContent,document.getElementById('systems-label').textContent]")
    assert shown == [f"{exported:,}", "system" if exported == 1 else "systems"], shown
    # The identity data behind the logins still ends at its exported count.
    assert final["identities"] == final["totalIdentities"], final
    restart(page)
    state = page.evaluate("window.rewindSnapshot()")
    # Back at the start: straight into the opening band (a frame may already have run).
    opening = page.evaluate("window.rewindPacing().milestones[0].position")
    assert state["position"] < opening + .25 and state["playing"] and not state["milestoneDone"], state["position"]
    page.close()
    print("Unattended dynamic duration, every milestone, exact final totals and restart passed")


def check_cinematic_arrivals(browser):
    harnesses = ("claude", "codex", "pi", "opencode", "gemini", "copilot", "cursor")
    end = len(harnesses) * 20
    data = {
        "version": 1, "demo": True, "start": 0, "end": end, "issues": {},
        "usageNote": "", "links": [],
        "sessions": [
            {"id": harness, "harness": harness, "start": i * 20, "end": end,
             "events": [{"at": at, "kind": "usage", "model": "example", "input": 100}
                        for at in (i * 20, end)]}
            for i, harness in enumerate(harnesses)
        ],
    }
    fixture = ROOT / "out/browser-cinematic.html"
    rewind.write_html(data, fixture)
    for width, height, reduced in ((1920, 1080, False), (1174, 602, False),
                                    (390, 844, False), (390, 667, False),
                                    (320, 568, False),
                                    (390, 844, True)):
        page = browser.new_page(viewport={"width": width, "height": height},
                                reduced_motion="reduce" if reduced else "no-preference")
        page.clock.install()
        page.goto(fixture.as_uri())
        page.locator("#start").click()
        page.mouse.move(0, 0)
        page.clock.run_for(1800)
        assert page.locator("#milestone.cinematic").is_visible()
        assert page.locator("#sessions").inner_text() == "1"
        assert page.locator(".harness-entry:not(.pending)").count() == 1
        box = page.locator("#milestone-card").bounding_box()
        spot = page.evaluate("window.rewindSnapshot().spotlight")
        aside = page.locator("aside").bounding_box()
        assert box["y"] + box["height"] < spot["y"]
        assert 0 < box["x"] < box["x"] + box["width"] <= width
        if width <= 720:
            assert spot["y"] + 24 < aside["y"]
        else:
            assert box["x"] + box["width"] < aside["x"]
        page.locator("#play").click()
        frozen = page.evaluate("window.rewindPlayback().milestoneElapsed")
        page.clock.run_for(1000)
        assert page.evaluate("window.rewindPlayback().milestoneElapsed") == frozen
        page.locator("#play").click()
        page.clock.run_for(4700)
        assert not page.locator("#milestone.cinematic").count()
        page.locator("#play").click()
        arrivals = [m for m in page.evaluate("window.rewindPacing().milestones")
                    if m["kind"] == "harness"]
        for index, beat in enumerate(arrivals[1:], 1):
            seek(page, beat["position"] - .05)
            page.locator("#play").click()
            page.clock.run_for(100)
            assert page.locator("#milestone").is_visible()
            before = page.evaluate("window.rewindSnapshot().position")
            page.clock.run_for(500)
            after = page.evaluate("window.rewindSnapshot().position")
            assert (after == before) if index == 1 else (after > before)
            band = page.locator("#milestone-card").bounding_box()
            spot = page.evaluate("window.rewindSnapshot().spotlight")
            assert band["x"] <= spot["x"] <= band["x"] + band["width"], (beat, band, spot)
            # Below the band and spotlit; with one orbit per tool it can sit well below.
            assert spot["y"] - band["y"] - band["height"] > 24, (beat, band, spot)
            assert spot["y"] < page.viewport_size["height"], (beat, band, spot)
            if beat["harness"] == "copilot" and not reduced:
                page.screenshot(path=str(ROOT / f"out/browser-arrival-{width}x{height}.png"))
            reading = page.evaluate("window.rewindPlayback()")
            page.clock.run_for(math.ceil(
                (reading["milestoneDuration"] - reading["milestoneElapsed"]) * 1000) + 100)
            assert not page.evaluate("window.rewindSnapshot().milestoneActive")
            assert page.evaluate(
                "id=>window.rewindAgentTrace(id).location", f"agent-{index + 1:04d}") == spot
            # Pause before the next seek; the last band can run on into the summary page.
            if page.locator("#play").is_visible():
                page.locator("#play").click()
            else:
                assert page.locator("#recap").is_visible()
        restart(page)
        page.clock.run_for(1800)
        assert page.locator("#milestone.cinematic").is_visible()
        seek(page, page.evaluate("window.rewindPlayback().duration"))
        assert not page.locator("#milestone.cinematic").count()
        assert page.evaluate("window.rewindSnapshot().displayedTokens == window.rewindSnapshot().totalTokens")
        page.close()
    print("Cinematic landing, nearby fixed arrivals, restart, reduced motion and five viewport sizes passed")


def check_pulse_and_cursor(browser):
    data = {
        "version": 1, "demo": True, "start": 0, "end": 4, "issues": {}, "usageNote": "",
        "sessions": [{"id": "pulse", "harness": "claude", "label": "Claude 001",
                      "coverage": "timing-only", "start": 0, "end": 4,
                      "events": [{"at": at, "kind": "activity", "model": "Unknown model"}
                                 for at in (0, .3, .6, .9, 4)]}],
        "links": [],
    }
    fixture = ROOT / "out/browser-pulse.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 960})
    page.clock.install()
    page.goto(fixture.as_uri())
    events = page.evaluate("window.rewindAgentTrace('agent-0001').events")
    # Nearby observations extend the pulse, rather than resetting its opacity.
    for event in events[1:4]:
        seek(page, event["p"] + .02)
        assert page.evaluate("window.rewindAgentTrace('agent-0001').opacity") > .9
    seek(page, events[3]["p"] + .85)
    assert page.evaluate("window.rewindAgentTrace('agent-0001').opacity") > 0
    seek(page, events[3]["p"] + 1.15)
    assert page.evaluate("window.rewindAgentTrace('agent-0001').opacity") == 0
    # Seeking into the real gap does not invent continuous activity.
    page.locator("#play").click()
    values = []
    for _ in range(8):
        page.clock.run_for(16)
        values.append(page.locator("#timeline").input_value())
    assert len(set(values)) >= 6, values
    page.close()
    print("Readable activity pulses, no fade resets and per-frame timeline updates passed")


def check_guided_motion(browser):
    def usage(at, model, count):
        return {"at": at, "kind": "usage", "model": model, "input": count, "output": 0}

    sessions = [
        {"id": "sender", "harness": "claude", "start": 0, "end": 20,
         "events": [usage(0, "model-a", 1000), usage(20, "model-a", 100)]},
        {"id": "receiver", "harness": "claude", "start": 6, "end": 20,
         "events": [usage(6, "model-b", 500), usage(12, "model-b", 3000), usage(20, "model-b", 100)]},
        {"id": "second", "harness": "codex", "start": 8, "end": 20,
         "events": [usage(8, "model-a", 0), usage(20, "model-a", 0)]},
    ]
    links = [{"at": 15, "from": "sender", "to": "receiver"}]
    data = rewind.finish(sessions, links, {}, True)
    data["firstMessage"] = links[0]
    fixture = ROOT / "out/browser-guided-motion.html"
    rewind.write_html(data, fixture)
    for width, height in ((1920, 1080), (1174, 602), (390, 844), (390, 667), (320, 568)):
        page = browser.new_page(viewport={"width": width, "height": height})
        page.clock.install()
        page.goto(fixture.as_uri())
        page.evaluate("document.fonts.ready")
        homes = page.evaluate("""['agent-0001','agent-0002','agent-0003']
            .map(id=>window.rewindAgentTrace(id).location)""")
        if width == 1920:
            page.locator("#start").click()
            page.clock.run_for(500)
            state = page.evaluate("window.rewindPlayback()")
            page.clock.run_for(max(0, int((state["milestoneDuration"] - 1.1 - state["milestoneElapsed"]) * 1000)))
            points = []
            for _ in range(32):
                page.clock.run_for(30)
                point = page.evaluate("window.rewindSnapshot().spotlight")
                if point:
                    points.append(point)
            a, b = points[0], points[-1]
            chord = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
            deviation = max(abs((b["x"] - a["x"]) * (p["y"] - a["y"]) -
                                (b["y"] - a["y"]) * (p["x"] - a["x"])) / chord for p in points)
            assert deviation > 8, "the landing should follow a visible curve"
            page.locator("#play").click()
            update = page.evaluate("window.rewindAgentTrace('agent-0002').events[1].p")
            seek(page, update - .01)
            page.locator("#play").click()
            page.clock.run_for(120)
            assert not page.evaluate("window.rewindPlayback().milestoneActive")
            fill = page.locator(".model-row").filter(has_text="model a").locator(".model-fill")
            widths = []
            for _ in range(10):
                page.clock.run_for(16)
                widths.append(fill.evaluate("el=>parseFloat(el.style.width)"))
            target = 1000 / 3500 * 100
            assert target < min(widths) < max(widths) < 100, widths
            assert all(a >= b for a, b in zip(widths, widths[1:]))
            page.locator("#play").click()
            assert abs(fill.evaluate("el=>parseFloat(el.style.width)") - target) < .001
        marker = page.evaluate("window.rewindSnapshot().firstMessageAt")
        seek(page, marker - .05)
        page.locator("#play").click()
        page.clock.run_for(700)
        assert page.evaluate("""['agent-0001','agent-0002','agent-0003']
            .map(id=>window.rewindAgentTrace(id).location)""") == homes
        page.locator("#play").click()
        page.clock.run_for(100)
        locations = page.evaluate("""['agent-0001','agent-0002','agent-0003']
            .map(id=>window.rewindAgentTrace(id).location)""")
        for i, a in enumerate(locations):
            for b in locations[i + 1:]:
                assert math.hypot(a["x"] - b["x"], a["y"] - b["y"]) > (32 if width <= 720 else 48)
        band = page.locator("#milestone-card").bounding_box()
        for point in locations[:2]:
            assert point["y"] > band["y"] + band["height"] + 24
            if width <= 720:
                aside_y = page.locator("aside").bounding_box()["y"]
                assert point["y"] + 24 < aside_y, (width, height, point, aside_y)
        # Painting that runs on real time rather than the page clock (CSS transitions,
        # layout after the click) can lag under load, so let it settle first. The page's
        # own clock stays still meanwhile, so the freeze is still what is checked.
        page.wait_for_timeout(300)
        # Paused agents take a small hop in turn to invite a hover, so their hit areas
        # are masked; everything else, and the story position, stays frozen. The idle hop
        # lifts a sprite up to 5 px (replay.js idleHop), a little above its hit box, so each
        # mask reaches that much higher. Nothing else is masked.
        hop = 5
        page.evaluate("""hop => {for(const b of document.querySelectorAll('.agent-hit')){const r=b.getBoundingClientRect(),m=document.createElement('div');
            m.className='qa-hop-mask';m.style.cssText=`position:fixed;left:${r.left}px;top:${r.top-hop}px;width:${r.width}px;height:${r.height+hop}px;pointer-events:none`;
            document.body.append(m);}}""", hop)
        hits = [page.locator(".agent-hit"), page.locator(".qa-hop-mask")]
        held = page.evaluate("window.rewindPlayback().position")
        paused = page.screenshot(mask=hits)
        page.clock.run_for(800)
        assert paused == page.screenshot(mask=hits), "manual pause must freeze the composition around the agents"
        page.evaluate("document.querySelectorAll('.qa-hop-mask').forEach(m=>m.remove())")
        assert page.evaluate("window.rewindPlayback().position") == held, "manual pause must hold the story"
        if width in (1920, 320):
            page.screenshot(path=str(ROOT / f"out/browser-guided-motion-{width}x{height}.png"))
        playback = page.evaluate("window.rewindPlayback()")
        for at in (0, marker - .5, marker + .5, playback["recapAt"], playback["duration"]):
            seek(page, at)
            assert page.evaluate("""['agent-0001','agent-0002','agent-0003']
                .map(id=>window.rewindAgentTrace(id).location)""") == homes, \
                "agents must not relocate during playback, seeking or model-panel growth"
        seek(page, playback["recapAt"] + .8)
        # The summary page's pictures hold their place (no drifting ending portraits).
        portraits = page.locator("#share-card").evaluate_all(
            "els=>els.map(el=>({x:el.getBoundingClientRect().x,y:el.getBoundingClientRect().y}))")
        assert len(portraits) == 1
        page.clock.run_for(500)
        assert page.locator("#share-card").evaluate_all(
            "els=>els.map(el=>({x:el.getBoundingClientRect().x,y:el.getBoundingClientRect().y}))") == portraits
        restart(page)
        page.clock.run_for(200)
        assert page.evaluate("""['agent-0001','agent-0002','agent-0003']
            .map(id=>window.rewindAgentTrace(id).location)""") == homes
        page.close()
    print("Opening landing, fixed agent positions, still ending portraits, smooth bars and paused frames passed")


# Every text node on the page, hidden dialogs included, but never script or style source.
PAGE_TEXT = "(()=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let t='',n;while((n=w.nextNode()))if(!n.parentElement.closest('script,style'))t+=n.nodeValue+' ';return t;})()"


def check_coverage(browser):
    at = rewind.timestamp("2026-09-01")
    missing = {"id": "missing", "harness": "claude", "start": at, "end": at,
               "coverage": "timing-only",
               "events": [{"at": at, "kind": "activity", "model": "Unknown model"}]}
    recorded = {"id": "recorded", "harness": "codex", "start": at, "end": at,
                "coverage": "transcript",
                "events": [{"at": at, "kind": "usage", "model": "example", "input": 0, "output": 0}]}
    later = dict(recorded, start=at + 30 * 86400, end=at + 30 * 86400,
                 events=[dict(recorded["events"][0], at=at + 30 * 86400)])
    later_missing = dict(missing, id="later-missing", start=later["start"], end=later["end"],
                         events=[dict(missing["events"][0], at=later["start"])])
    later_known = [dict(later, id=f"later-{i}") for i in range(19)]
    cases = [
        ("empty", [], False), ("unavailable", [missing], True),
        ("partial", [missing, recorded], True), ("recorded", [recorded], False),
        ("recovered", [missing, later], True),
        ("exactly-90", [missing, later_missing, *later_known[:9]], True),
        ("mostly-recovered", [missing, later_missing, *later_known], True),
    ]
    for name, sessions, partial in cases:
        data = rewind.finish(sessions, [], {}, True)
        fixture = ROOT / f"out/browser-coverage-{name}.html"
        rewind.write_html(data, fixture)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.clock.install()
        page.goto(fixture.as_uri())
        snapshot = page.evaluate("window.rewindSnapshot()")
        recovered = name in ("recovered", "mostly-recovered")
        assert snapshot["usageCoverage"]["status"] == (
            "partial" if recovered or name == "exactly-90" else name)
        assert page.locator("#coverage-mark").is_visible() == partial
        if name == "unavailable":
            assert "unavailable" in page.locator("#coverage-note").inner_text()
            seek(page, 0)
            assert page.locator("#models-note").is_visible()
            seek(page, page.evaluate("window.rewindPlayback().duration"))
            page.locator("#recap-models-toggle").click()
            assert page.locator("#recap-coverage").is_visible()
            assert "unavailable" in page.locator("#recap-coverage").inner_text()
            assert snapshot["tokens"] == 0
        if recovered:
            assert snapshot["fullUsageFrom"] is not None
            assert "more than 90%" in page.locator("#coverage-note").text_content()
            assert "can still be incomplete" in page.locator("#coverage-note").text_content()
            assert "every 7-day stretch shown" in page.locator("#coverage-note").text_content()
        elif name in ("partial", "exactly-90"):
            assert snapshot["fullUsageFrom"] is None
            assert not page.evaluate("window.rewindPacing().milestones.some(m=>m.kind==='coverage')")
        if name == "mostly-recovered":
            marker = snapshot["coverageAt"]
            for width, height in ((1920, 1080), (390, 844), (320, 568)):
                page.set_viewport_size({"width": width, "height": height})
                seek(page, marker - .05)
                page.locator("#play").click()
                page.clock.run_for(100)
                assert page.evaluate("window.rewindPlayback().milestoneActive")
                page.clock.run_for(800)
                assert page.locator("#milestone-card").evaluate(
                    "el=>Number(getComputedStyle(el).opacity)>=.99")
                assert page.locator("#milestone-title").inner_text().strip()
                assert page.locator("#milestone-context").inner_text().strip()
                assert page.locator("#models").evaluate("el=>el.classList.contains('spotlit')")
                for selector in ("#milestone-card", "#milestone-context"):
                    box = page.locator(selector).bounding_box()
                    assert 0 <= box["x"] and box["x"] + box["width"] <= width
                    assert 0 <= box["y"] and box["y"] + box["height"] <= height
                    assert page.locator(selector).evaluate(
                        "el=>el.scrollHeight<=el.clientHeight && el.scrollWidth<=el.clientWidth")
                page.screenshot(path=str(ROOT / f"out/browser-coverage-mostly-{width}x{height}.png"))
                page.locator("#play").click()
                elapsed = page.evaluate("window.rewindPlayback().milestoneElapsed")
                page.clock.run_for(5000)
                assert page.evaluate("window.rewindPlayback().milestoneElapsed") == elapsed
                page.locator("#play").click()
                duration = page.evaluate("window.rewindPlayback().milestoneDuration")
                page.clock.run_for(math.ceil(duration * 1000) + 100)
                assert page.evaluate("window.rewindPlayback().position") > marker
                page.locator("#play").click()
        # No "week" shows anywhere, the About notes included, in every coverage state.
        assert not re.search(r"\bweeks?\b", page.evaluate(PAGE_TEXT), re.I), name
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.close()
    print("Coverage states, strict >90% threshold, readable milestone and automatic continuation passed")


def check(page, file, screenshot):
    errors = []
    requests = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    page.goto(file.as_uri())
    playback = page.evaluate("window.rewindPlayback()")
    duration = playback["duration"]
    # Do not pin the exact intro copy: it is rewritten by design. Look it up by id.
    assert page.locator("#intro h2").first.inner_text().strip()
    assert page.locator("#start").is_visible()
    assert page.locator("#intro svg, .brand svg").count() >= 1, "logo mark missing"
    box = page.locator("#universe").bounding_box()
    assert box["x"] == 0 and box["y"] == 0
    assert box["width"] == page.viewport_size["width"]
    assert box["height"] == page.viewport_size["height"]
    assert not page.locator("footer").is_visible()
    # The scrubber is no tab stop behind the landing until Play.
    assert not page.locator("#timeline").is_visible()
    early = page.locator(".harness-entry:not(.pending)").count()
    assert early < page.locator(".harness-entry").count(), "legend should fill in over time"
    assert page.locator(".beat-mark").count() >= 2
    assert page.locator(".beat-mark.passed").count() == 0
    page.locator("#start").click()
    # The first agent gets a large cinematic introduction before joining the scene.
    for _ in range(60):
        if page.locator("#milestone").is_visible():
            break
        time.sleep(.05)
    assert page.locator("#milestone").is_visible()
    assert page.locator("#milestone-title").inner_text().strip()
    assert page.locator("#milestone").evaluate("el=>el.classList.contains('cinematic')")
    assert page.locator(".milestone-card").evaluate("(el)=>el.scrollHeight <= el.clientHeight")
    # The opening stays clear of the counters and leaves room for the landing.
    card = page.locator(".milestone-card").bounding_box()
    assert card["height"] < page.viewport_size["height"] * .45, card
    assert card["x"] + card["width"] < page.locator("aside").bounding_box()["x"], card
    spot = page.evaluate("window.rewindSnapshot().spotlight")
    assert spot is not None
    assert not (card["x"] <= spot["x"] <= card["x"] + card["width"]
                and card["y"] <= spot["y"] <= card["y"] + card["height"]), (card, spot)
    # The opening band plays through: hovering it neither holds it nor resizes it.
    time.sleep(.7)  # let the entry animation settle before measuring
    box = page.locator("#milestone-card").bounding_box()
    page.locator("#milestone-card").hover()
    time.sleep(.3)
    held_box = page.locator("#milestone-card").bounding_box()
    assert [round(v) for v in box.values()] == [round(v) for v in held_box.values()], (box, held_box)
    assert not page.evaluate("window.rewindPlayback().milestoneHeld")
    running = page.evaluate("window.rewindPlayback().milestoneElapsed")
    time.sleep(.4)
    assert page.evaluate("!window.rewindPlayback().milestoneActive || window.rewindPlayback().milestoneElapsed > %r" % running)
    page.screenshot(path=str(screenshot.with_name(screenshot.stem + "-arrival.png")))
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] + 260)
    time.sleep(.3)
    assert not page.evaluate("window.rewindPlayback().milestoneHeld")
    # The band's only button is its Skip.
    assert page.locator("#milestone button").evaluate_all("els=>els.map(e=>e.id)") == ["milestone-skip"]
    page.locator("#milestone").wait_for(state="hidden", timeout=15000)
    for _ in range(40):
        if page.evaluate("window.rewindSnapshot().position > .3"):
            break
        time.sleep(.1)
    else:
        raise AssertionError("Playback did not advance")
    page.locator("#play").click()
    marker = page.evaluate("window.rewindSnapshot().firstMessageAt")
    if marker is not None:
        seek(page, max(0, marker - .05))
        page.locator("#play").click()
        for _ in range(40):
            if page.locator("#milestone").is_visible():
                break
            time.sleep(.05)
        assert page.locator("#milestone").is_visible()
        stopped = page.evaluate("window.rewindPlayback().position")
        time.sleep(.15)
        assert page.evaluate("window.rewindPlayback().position") == stopped
        assert page.locator(".milestone-card").evaluate("(el)=>el.scrollHeight <= el.clientHeight")
        assert page.locator("#milestone-text").count() == 0
        assert "text" not in page.evaluate(
            "JSON.parse(document.getElementById('rewind-data').textContent).firstMessage")
        page.screenshot(path=str(screenshot.with_name(screenshot.stem + "-message.png")))
        page.locator("#milestone").wait_for(state="hidden", timeout=15000)
        page.locator("#play").click()
    coverage = page.evaluate("window.rewindSnapshot().coverageAt")
    if coverage is not None:
        seek(page, max(0, coverage - .05))
        page.locator("#play").click()
        for _ in range(40):
            if page.locator("#milestone").is_visible():
                break
            time.sleep(.05)
        assert page.locator("#milestone").is_visible()
        assert page.locator("#milestone-title").inner_text().strip()
        assert page.locator("#milestone-art").is_visible()
        assert page.locator(".milestone-card").evaluate("(el)=>el.scrollHeight <= el.clientHeight")
        page.screenshot(path=str(screenshot.with_name(screenshot.stem + "-coverage.png")))
        page.locator("#milestone").wait_for(state="hidden", timeout=15000)
        page.locator("#play").click()
    middle = min(playback["recapAt"] - .5, duration * .55)
    seek(page, middle)
    check_timeline_labels(page)
    assert page.locator(".harness-entry:not(.pending)").count() > early
    passed = page.locator(".beat-mark.passed")
    assert passed.count() > 0
    assert page.locator(".beat-mark.passed:not(.no-label) b").count() > 0
    snapshot = page.evaluate("window.rewindSnapshot()")
    assert round(snapshot["displayedTokens"]) == snapshot["tokens"]
    assert page.locator("aside .counter").count() == 4
    assert page.locator("#spark, #message-list, #active").count() == 0
    bars = page.locator("#model-bars .model-row")
    seen = len(snapshot["models"])
    assert 0 < bars.count() == (seen if seen <= 6 else 7)
    partial = snapshot["usageCoverage"]["status"] in ("partial", "unavailable")
    unavailable = snapshot["usageCoverage"]["status"] == "unavailable"
    assert bool(page.locator("#models-note").inner_text().strip()) == unavailable
    if partial:
        assert any(word in page.locator("#coverage-note").text_content()
                   for word in ("incomplete", "unavailable"))
    assert page.locator("#coverage-mark").is_visible() == partial
    assert bars.first.locator(".model-name").inner_text()
    clock = snapshot["clock"]
    assert all(a["at"] <= b["at"] and a["p"] <= b["p"] for a, b in zip(clock, clock[1:]))
    page.screenshot(path=str(screenshot))
    # Counters advance during playback and settle to exact values at pause.
    page.locator("#play").click()
    previous = page.evaluate("window.rewindSnapshot()")
    time.sleep(.3)
    following = page.evaluate("window.rewindSnapshot()")
    assert following["position"] > previous["position"]
    assert following["displayedTokens"] >= previous["displayedTokens"]
    assert following["displayedTokens"] <= following["tokens"]
    page.locator("#play").click()
    seek(page, duration)
    snapshot = page.evaluate("window.rewindSnapshot()")
    assert snapshot["tokens"] == snapshot["totalTokens"]
    assert round(snapshot["displayedTokens"]) == snapshot["tokens"]
    assert page.locator("#recap").is_visible()
    seek(page, duration * .2)
    assert page.evaluate("window.rewindSnapshot().tokens") < snapshot["totalTokens"]
    assert not page.locator("#recap").is_visible()
    page.locator("#about-button").click()
    assert page.locator("#about").is_visible()
    page.locator("#close-about").click()
    # Play into the end: the story opens at the start of the summary and waits;
    # skipping it plays the card page in and the replay finishes on its own.
    recap_at = page.evaluate("window.rewindPlayback().recapAt")
    seek(page, recap_at - .3)
    time.sleep(.15)
    page.locator("#play").click()
    for _ in range(80):
        if page.evaluate("window.rewindPlayback().map"):
            break
        time.sleep(.05)
    # The access map comes first, then the pack.
    assert page.evaluate("window.rewindPlayback().map") and not page.evaluate("window.rewindPlayback().story"), "playing into the end opens the map"
    assert page.evaluate("window.rewindPlayback().position") == recap_at
    time.sleep(.2)
    assert page.evaluate("window.rewindPlayback().position") == recap_at, "the map waits for the viewer"
    skip_map(page)
    assert page.evaluate("window.rewindPlayback().story"), "the map's Skip opens the pack"
    assert page.evaluate("window.rewindPlayback().position") == recap_at, "the story waits for the viewer"
    skip_story(page)
    for _ in range(240):
        if page.evaluate("window.rewindPlayback().finished"):
            break
        time.sleep(.05)
    assert page.evaluate("window.rewindPlayback().finished")
    # The bar ends where the replay hands over to the pack, so at the
    # end the cursor sits at the very end of the bar (recapAt), not short of it.
    assert abs(float(page.locator("#timeline").input_value()) - recap_at) < 1e-6
    assert page.locator("#timeline").get_attribute("max") is not None and abs(float(page.locator("#timeline").get_attribute("max")) - recap_at) < 1e-6
    assert page.locator("#recap").is_visible() and page.locator("#again").is_visible()
    assert not page.evaluate("window.rewindPlayback().playing")
    # The natural end opens Share My Card; Escape lands on the card page.
    assert page.locator("#share-dialog").evaluate("d=>d.open&&d.matches(':modal')"), "the end of the run opens Share My Card"
    assert page.evaluate("document.getElementById('share-dialog').contains(document.activeElement)"), "focus goes into the dialog"
    close_share_if_open(page)
    # The dialog's close event (a task after Escape) gives focus back to Share My Card.
    page.wait_for_function("() => document.activeElement && document.activeElement.id === 'open-share'", timeout=2000)
    assert not errors, errors
    assert all(url.startswith("file:") for url in requests), requests
    return snapshot


def assert_card_in_view(page):
    """The share card and its Save button fit a desktop screen inside the share
    pop-up; the card page behind it may scroll."""
    opened = not page.locator("#share-dialog").evaluate("d=>d.open")
    if opened:
        open_share(page)
    width, height = page.viewport_size["width"], page.viewport_size["height"]
    for selector in ("#share-card", "#save-card"):
        box = page.locator(selector).bounding_box()
        assert box and box["y"] >= 0 and box["y"] + box["height"] <= height + 1, (selector, box)
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (selector, box)
    if opened:
        close_share(page)


def check_profiles(browser):
    gallery = build_profile_preview(ROOT / "out/browser-profile-preview")
    page = browser.new_page(viewport={"width": 1440, "height": 960})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(gallery.as_uri())
    assert page.locator("#level-gallery strong").all_text_contents() == [
        "Uncharted", "Stargazer", "Orbiter", "Voyager"]
    assert page.locator("#badge-gallery strong").all_text_contents() == [
        "Mission Control", "Scout", "Night Watch", "Comet"]
    assert page.locator("#persona-gallery .character").count() == len(rewind.PERSONAS)
    portraits = page.locator("#level-gallery canvas, #badge-gallery canvas").evaluate_all(
        "nodes=>nodes.map(node=>node.toDataURL())")
    assert len(set(portraits)) == 8, "all portraits must have distinct artwork"
    # Each persona is its own photo, decoded and shown (no pixel-art emblems).
    photos = page.locator("#persona-gallery img").evaluate_all(
        "nodes=>nodes.map(n=>[n.currentSrc.slice(0,40)+n.currentSrc.length,n.complete&&n.naturalWidth>0])")
    assert len(photos) == len(rewind.PERSONAS) and all(ok for _, ok in photos), photos
    assert len({src for src, _ in photos}) == len(rewind.PERSONAS), "every persona has its own photo"
    assert page.locator("#persona-gallery canvas").count() == 0
    assert page.locator("#persona-gallery strong").all_text_contents() == [
        "The Red Giant", "The Satellite", "The Constellation", "The Eclipse", "The Supernova",
        "The Orbiter", "The Moon", "The Galaxy"]
    titles = {"uncharted": "Uncharted", "missionControl": "Mission Control",
              "nightWatch": "Night Watch"}
    for identity in ("uncharted", "stargazer", "orbiter", "voyager", "scout", "missionControl",
                     "nightWatch", "comet"):
        page.locator(f'[data-id="{identity}"]').click()
        frame = page.frame_locator("#example")
        frame.locator("#recap").wait_for(state="visible")
        if identity in ("uncharted", "stargazer", "orbiter", "voyager"):
            for _ in range(50):
                if frame.locator("#rank-title").inner_text() == titles.get(identity, identity.capitalize()):
                    break
                page.wait_for_timeout(100)
            assert frame.locator("#rank-title").inner_text() == titles.get(identity, identity.capitalize())
        else:
            title = titles.get(identity, identity.capitalize())
            # The frame swaps documents; wait for the new one rather than read the old one.
            for _ in range(50):
                if title in frame.locator("#profile-badges").inner_text():
                    break
                page.wait_for_timeout(100)
            assert title in frame.locator("#profile-badges").inner_text()
    page.locator("#phone").click()
    assert page.locator("#example").bounding_box()["width"] == 390
    source = gallery.parent / "example-combined.html"
    page.goto(source.as_uri() + "#recap")
    assert page.locator("#rank-title").inner_text() == "Voyager"
    # The level and each earned badge are rows in the card page's Level
    # tab, in the fixed order; the tab shows the level's name. Folded, the page does not
    # show them; open, each badge shows once.
    rows = page.locator("#profile-badges .badge-row .level-head strong").all_text_contents()
    assert rows == ["Mission Control", "Scout"], rows
    badges = page.locator("#profile-badges").text_content()
    assert "Night Watch" not in badges and "Comet" not in badges
    assert page.locator("#level-count").inner_text() == "Voyager"
    assert "Voyager" in page.locator("#level-toggle").get_attribute("aria-label")
    assert page.locator("#recap").inner_text().count("Mission Control") == 0
    page.locator("#level-toggle").click()
    assert_tab(page, "level-toggle")
    titles = page.locator("#recap .level-head strong:visible").all_inner_texts()
    assert titles == ["Voyager", "Mission Control", "Scout"], (titles, "the level and each badge once on the card page")
    assert page.locator("#persona-panel, #recap-profile, #why-persona").count() == 0
    picture = page.locator("#rank-portrait").evaluate("canvas=>canvas.toDataURL()")
    for width, height in ((1920, 1080), (1440, 960), (1174, 602), (800, 450),
                          (390, 844), (320, 568)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(50)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator("#recap").evaluate("el=>el.scrollWidth<=el.clientWidth")
        if (width, height) == (1920, 1080):
            assert_card_in_view(page)
            page.screenshot(path=str(gallery.parent / "finale-desktop.png"))
        if width == 390:
            page.locator("#recap").evaluate("el=>el.scrollTop=0")
            page.screenshot(path=str(gallery.parent / "finale-mobile.png"))
        # Watch Again and Share My Card (the sticky bar) and the tabs, inside the screen.
        for selector in ("#again", "#open-share", "#recap-access-title", "#level-toggle", "#storage-toggle"):
            node = page.locator(selector)
            if selector == "#recap-access-title" and not node.is_visible():
                continue  # this example reached no systems
            node.scroll_into_view_if_needed()
            box, recap = node.bounding_box(), page.locator("#recap").bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= width, (selector, box)
            assert box["y"] >= recap["y"] - 1, (selector, box)
            assert box["y"] + box["height"] <= recap["y"] + recap["height"] + 1, (selector, box)
        # The Level tab holds the level line and the badges, inside the screen.
        # Short landscape phones (under 500 px tall) may scroll; their width still fits.
        page.locator("#level-toggle").click()
        assert page.locator("#level-panel").is_visible()
        for selector in ("#rank-portrait", "#rank-title", "#profile-badges"):
            node = page.locator(selector)
            node.scroll_into_view_if_needed()
            box, recap = node.bounding_box(), page.locator("#recap").bounding_box()
            assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, selector, box)
            if height >= 600:
                assert box["y"] >= recap["y"] - 1 and box["y"] + box["height"] <= recap["y"] + recap["height"] + 1, (width, selector, box)
        assert_level_rows(page, width)
        # Save My Card sits in the share pop-up, reachable at every size.
        open_share(page)
        page.locator("#save-card").scroll_into_view_if_needed()
        box = page.locator("#save-card").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, box)
        assert box["y"] >= 0 and box["y"] + box["height"] <= height + .5, (width, box)
        close_share(page)
        assert page.locator("#rank-portrait").evaluate("canvas=>canvas.toDataURL()") == picture
    page.locator("#about-button").click()
    # The rules sit in a collapsed "Level, badges and personalities" section.
    page.locator("details:has(#profile-note) summary").click()
    assert "Asia/Jerusalem" in page.locator("#profile-note").inner_text()
    assert "All earned badges:" in page.locator("#profile-earned").inner_text()
    page.locator("#close-about").click()
    page.locator("#again").click()
    assert page.locator("#recap").is_hidden()
    seek(page, page.evaluate("window.rewindPlayback().duration"))
    assert page.locator("#rank-title").inner_text() == "Voyager"
    page.goto("about:blank")
    page.goto((gallery.parent / "example-allBadges.html").as_uri() + "#recap")
    text = page.locator("#profile-badges").inner_text()
    order = [text.find(name) for name in ("Mission Control", "Scout", "Night Watch", "Comet")]
    assert all(i >= 0 for i in order) and order == sorted(order), text
    page.set_viewport_size({"width": 1920, "height": 1080})
    assert_card_in_view(page)
    page.screenshot(path=str(gallery.parent / "all-badges-desktop.png"))
    # Every badge row of the Level tab fits a phone, each picture beside its words.
    for width, height in ((390, 844), (320, 568)):
        page.set_viewport_size({"width": width, "height": height})
        page.locator("#level-toggle").click()
        assert page.locator("#profile-badges .badge-row").count() == 4
        box = page.locator("#story-level").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, box
        assert_level_rows(page, width)
    assert not errors, errors
    page.close()
    print("Rank rules, all portraits, gallery selection, the Level tab, mobile scrolling and restart passed")


def assert_level_rows(page, width):
    """Each level and badge row in the Level tab: a picture beside its words, never
    over them, inside the screen, with readable type."""
    rows = page.evaluate("""() => [...document.querySelectorAll('#story-level .level-row')].filter(r=>r.getClientRects().length).map(r=>{
        const p=r.querySelector('.rank-portrait').getBoundingClientRect(),t=r.querySelector('.level-text').getBoundingClientRect();
        return {w:p.width,h:p.height,gap:t.left-p.right,left:Math.min(p.left,t.left),right:Math.max(p.right,t.right),
          fonts:[...r.querySelectorAll('.level-text span, .level-text strong')].map(n=>parseFloat(getComputedStyle(n).fontSize))};})""")
    assert rows, "the Level tab shows the level"
    for row in rows:
        assert row["w"] > 0 and row["gap"] >= 0, (width, "a picture runs into its words", row)
        assert row["left"] >= 0 and row["right"] <= width + .5, (width, row)
        assert all(v >= 14 for v in row["fonts"]), (width, row)


# Words and phrases the research review banned from the screen.
BANNED = ("helpers", "child identit", "First Light", "MCP", "keys to get in", "the keys your agents",
          "never read", "Sends nothing to Cyera", "percentile", "Copy the prompt",
          "may not be recoverable", "Each MCP connector", "A connector,")


def visible_text(page):
    """Rendered text, without the copyable tidy-up prompt (text for the user's own agent)."""
    return page.evaluate("""() => {
        const pre=document.getElementById('tidy-text'),keep=pre?pre.textContent:'';
        if(pre)pre.textContent='';
        const text=document.body.innerText+' | '+[...document.querySelectorAll('[aria-label]')].map(e=>e.getAttribute('aria-label')).join(' | ');
        if(pre)pre.textContent=keep;
        return text;
    }""")


def assert_no_banned(text, where):
    import re
    for word in BANNED:
        assert word.lower() not in text.lower(), f"{where}: banned on screen: {word!r}"
    # Unnamed connectors share one row; they are never numbered.
    assert not re.search(r"\bConnector \d", text), f"{where}: numbered connector on screen"
    assert "\u2014" not in text and "\u2013" not in text, f"{where}: no em or en dashes"


def section_boxes(page, selector=".finale-side > *"):
    return page.evaluate("""(selector) => [...document.querySelectorAll(selector)]
        .filter(el=>el.offsetParent!==null&&el.getBoundingClientRect().height>0)
        .map(el=>{const r=el.getBoundingClientRect();return {id:el.id||el.className,top:r.top,bottom:r.bottom,left:r.left,right:r.right};})""", selector)


def check_round3(browser, file):
    """The page sits cleanly at four sizes with
    every tab shown in turn; the systems counter opens the access list beside the counters; access never
    clips; shares open a tab first and keep X under 280; banned words stay off
    screen; Assets move."""
    import json, re
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    for width, height in ((1440, 900), (1280, 800), (800, 600), (390, 844)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri() + "#recap")
        wait_ready(page)
        page.wait_for_timeout(3200)
        assert page.locator("#recap").is_visible()
        assert not page.evaluate("window.rewindStory().open"), "#recap goes straight to the card page"
        # The details are tabs. Access is selected; the other panels wait.
        assert page.locator(".details, .detail, .again-row, #replay-story").count() == 0, "no Details pills"
        assert page.locator("#recap-identities-toggle, #recap-identities-panel, #recap-identities-list").count() == 0, "no Identities tab"
        assert_tab(page, "recap-access-title")
        assert page.locator("#recap-models-panel").is_hidden()
        assert page.locator("#recap-systems-count").inner_text() == str(data["identities"]["systemCount"])
        page.locator("#recap-models-toggle").click()
        assert page.locator("#recap-access-panel").is_hidden()
        page.locator("#recap-access-title").click()
        assert_tab(page, "recap-access-title")
        assert page.locator("#recap-access-panel").is_visible()
        # The Access panel shows every system: no "+N more" inside it.
        assert page.locator("#recap-access-bars .recap-row").count() == data["identities"]["systemCount"], "every system listed"
        assert "more" not in page.locator("#recap-access-panel").inner_text().lower().split()
        page.locator("#storage-toggle").click()
        page.locator(".tidy-prompt summary").click()
        # Every tab in turn, with everything inside it open.
        for tab in TABS:
            page.locator("#" + tab).click()
            assert_tab(page, tab)
            page.locator("#recap").evaluate("el=>el.scrollTop=0")
            page.wait_for_timeout(100)
            where = (width, tab)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (where, "page overflows sideways")
            assert page.locator("#recap").evaluate("el=>el.scrollWidth<=el.clientWidth"), (where, "summary overflows sideways")
            panel = page.locator("#" + page.locator("#" + tab).get_attribute("aria-controls"))
            assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth+1"), (where, "the panel overflows sideways")
            # The title, the tabs and the one open panel, stacked. On wide screens the tabs
            # and the panel share one row (the side rail). The product line
            # moved onto the button row (check_card_page covers its place there).
            boxes = section_boxes(page)
            assert len(boxes) >= (2 if any(b["id"] == "finale-board" for b in boxes) else 3), (where, boxes)
            assert page.locator(".finale-actions .product-line").count() == 1, (where, "the product line sits on the button row")
            for a, b in zip(boxes, boxes[1:]):
                # Airy and never overlapping: at least 20 px between stacked sections.
                assert b["top"] - a["bottom"] >= 20, (where, a["id"], b["id"], b["top"] - a["bottom"])
            for box in boxes:
                assert box["left"] >= 0 and box["right"] <= width + .5, (where, box)
            # Readable type: nothing visible on the page under 14 px.
            small = page.evaluate(SMALL_TEXT, "#recap *")
            assert not small, (where, small)
            assert_no_banned(visible_text(page), f"summary {width}x{height} {tab}")
        page.locator("#recap-access-title").click()
        # The Access panel opens with how many acted as you, then each system
        # with how agents got in and how many agents and sub-agents used it (the export's).
        panel_text = page.locator("#recap-access-panel").inner_text()
        assert "System and how agents got in" in panel_text and "Agents and sub-agents that used it." in panel_text, panel_text
        account = next(x for x in data["identities"]["list"] if x["kind"] == "account")
        assert page.evaluate("window.rewindSnapshot().finalAsYou") == account["agents"]
        assert page.locator("#recap-you").is_visible() and page.locator("#recap-you").inner_text() == as_you_line(account["agents"])
        counted = {SHOWN_NAME.get(k, k): v for k, v in data["identities"]["systems"].items() if v["counted"]}
        rows = page.evaluate("""() => [...document.querySelectorAll('#recap-access-bars .recap-row')].map(r=>
            [r.querySelector('.recap-row-name > span').textContent,r.querySelector('.recap-row-name small')?.textContent||'',r.querySelector('strong').textContent])""")
        assert {n: int(c.replace(",", "")) for n, _, c in rows} == {n: v["agents"] for n, v in counted.items()}, rows
        assert all(detail for _, detail, _ in rows), ("every system says how agents got in", rows)
        # One systems number, the export's.
        assert page.locator("#recap-systems-count").inner_text() == str(data["identities"]["systemCount"])
        page.screenshot(path=str(ROOT / f"out/browser-r3-summary-{width}x{height}.png"))
        # The share pop-up, with How sharing works open: no sideways scroll, readable type,
        # no banned words, and the card in view together with Save at desktop sizes.
        open_share(page)
        page.locator("#share-how summary").click()
        assert page.locator("#share-dialog").evaluate("d=>d.scrollWidth<=d.clientWidth+1"), (width, "the pop-up scrolls sideways")
        small = page.evaluate(SMALL_TEXT, "#share-dialog *")
        assert not small, (width, "share pop-up", small)
        assert_no_banned(visible_text(page), f"share pop-up {width}x{height}")
        if width >= 1280:
            assert_card_in_view(page)
        page.screenshot(path=str(ROOT / f"out/browser-r3-share-{width}x{height}.png"))
        close_share(page)
        assert not errors, errors
        page.close()
    # Shares: with Post with Card, Share On X and Share On LinkedIn put the
    # card image on the clipboard and open the post with its text, so one paste adds the card.
    context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    context.route("https://x.com/**", lambda route: route.fulfill(content_type="text/html", body="<title>X</title>"))
    context.route("https://www.linkedin.com/**", lambda route: route.fulfill(content_type="text/html", body="<title>LinkedIn</title>"))
    page = context.new_page()
    page.set_default_timeout(8000)
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    posts = page.evaluate("window.rewindPosts()")
    assert posts["xLength"] <= 280, posts
    assert "Runs on my computer. Nothing is uploaded." in posts["linkedin"]
    # The repo link goes in only once the repository opens for everyone.
    public = data["invite"]["public"]
    assert (data["invite"]["url"] in posts["linkedin"]) == public, posts
    assert (data["invite"]["url"] in posts["x"]) == public, posts
    assert "AI tokens" in posts["linkedin"] and "/Users/" not in posts["linkedin"]
    assert "attached" not in posts["linkedin"].lower(), "The page cannot attach the card"
    open_share(page)
    paste = page.locator("#share-paste")
    assert paste.is_visible() and paste.locator("kbd").count() == 1, "one line says the whole job: paste once"
    keys = paste.locator("kbd").inner_text()
    assert keys in ("\u2318V", "Ctrl+V"), keys
    for button, site, start in (("#share-x", "X", "https://x.com/intent/tweet?text="),
                                ("#share-linkedin", "LinkedIn", "https://www.linkedin.com/feed/?shareActive=true&text=")):
        page.evaluate("navigator.clipboard.writeText('')")
        with page.expect_popup() as popup:
            page.locator(button).click()
        assert popup.value.url.startswith(start), popup.value.url
        page.wait_for_timeout(400)
        types = page.evaluate("async()=>(await navigator.clipboard.read()).flatMap(i=>i.types)")
        assert "image/png" in types, (site, "the card is on the clipboard", types)
        status = page.locator("#video-status").inner_text()
        assert site in status and keys in status, (site, status)
        popup.value.close()
    saved_status = status
    page.locator("#share-how summary").click()
    page.locator('#post-with [data-post="text"]').click()
    assert not page.locator('#post-with [data-post="video"]').is_visible(), "Video only after a video was saved"
    with page.expect_popup() as popup:
        page.locator("#share-linkedin").click()
    assert popup.value.url.startswith("https://www.linkedin.com/feed/?shareActive=true&text="), popup.value.url
    page.wait_for_timeout(200)
    assert page.locator("#video-status").inner_text().strip() not in ("", saved_status), "Share On LinkedIn says what happened"
    assert page.evaluate("navigator.clipboard.readText()") == page.evaluate("window.rewindPosts().linkedin")
    popup.value.close()
    # No Copy Invite For Friends on the card page.
    assert page.locator("#copy-invite").count() == 0
    context.close()
    # During the replay: the Lime systems counter is a number and a label, not
    # a button. The access list shows whole rows, folding the rest behind "See All",
    # which opens the full list inside the panel on desktop, scrolling in its room.
    total = len(data["identities"]["systems"])
    for width, height in ((1440, 900), (1280, 800), (800, 600)):
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(file.as_uri())
        wait_ready(page)
        page.locator("#start").click()
        seek(page, page.evaluate("window.rewindPlayback().recapAt") - .5)
        # Paused, so the summary cannot arrive mid-check on a busy machine.
        if page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        page.wait_for_timeout(100)
        assert page.locator("#identities-toggle, #identities-pop, #identities-list, #identities-note").count() == 0
        assert page.locator("#systems-note").inner_text() == "Reached outside this computer."
        counter = page.locator("#systems-count")
        assert page.locator("#systems-toggle, #systems-counter button, #systems-counter .chevron").count() == 0, (width, "the counter is not a button")
        assert counter.evaluate("el=>el.tagName") == "DIV" and counter.get_attribute("aria-expanded") is None
        counter.click()
        page.wait_for_timeout(50)
        assert page.locator("#access-pop").is_hidden(), (width, "a click on the counter opens nothing")
        aside = page.locator("aside").bounding_box()
        assert "identit" not in page.locator("aside").inner_text().lower(), (width, "the replay panel talks about systems, not identities")
        inner = aside["y"] + aside["height"]
        rows = page.locator("#access-bars .access-pill").all()
        assert rows, "access rows"
        for row in rows:
            box = row.bounding_box()
            assert box["y"] + box["height"] <= inner + .5, (width, "access row clipped", box, aside)
        more = page.locator("#access-more")
        if more.is_visible():
            box = more.bounding_box()
            assert box["y"] + box["height"] <= inner + .5, (width, "more row clipped")
            # The panel link reads "See All"; the ring already shows "+N".
            assert more.inner_text() == "See All" and more.get_attribute("aria-label") == f"See all {total} systems and places", more.inner_text()
            assert more.get_attribute("aria-expanded") == "false" and more.get_attribute("aria-controls") == "access-bars"
            more.click()
            page.wait_for_timeout(50)
            # Desktop, any height: the full list opens in the panel, never as a side panel.
            assert page.locator("#access-pop").is_hidden(), (width, "no side pop-up on desktop")
            assert more.get_attribute("aria-expanded") == "true" and more.inner_text() == "See Fewer", (width, more.inner_text())
            assert page.locator("#access-bars .access-pill").count() == total
            bars = page.locator("#access-bars").bounding_box()
            assert bars["y"] + bars["height"] <= inner + .5, (width, "the open list stays in the panel", bars, aside)
            # Opened rows keep their height; the list scrolls instead.
            first = page.locator("#access-bars .access-pill").first.bounding_box()
            assert first["height"] >= 34, (width, "rows squeezed when open", first)
            scroll = page.locator("#access-bars").evaluate("el=>({h:el.scrollHeight,c:el.clientHeight,o:getComputedStyle(el).overflowY})")
            assert scroll["h"] <= scroll["c"] + 1 or scroll["o"] in ("auto", "scroll"), (width, "the open list scrolls", scroll)
            # Every named system, then the places on this computer.
            assert "identit" not in page.locator("aside").inner_text().lower()
            page.keyboard.press("Escape")
            assert more.get_attribute("aria-expanded") == "true", (width, "Escape leaves the inline list open")
            more.click()
            page.wait_for_timeout(50)
            assert more.get_attribute("aria-expanded") == "false" and more.inner_text() == "See All", (width, "See Fewer folds it")
        assert aside["y"] + aside["height"] < page.locator("#timeline-label").bounding_box()["y"], (width, "panel meets the date pill")
        assert_no_banned(visible_text(page), f"replay {width}x{height}")
        page.close()
    # Phone: the first access row plus "+N", which opens the full list above the strip.
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#start").click()
    seek(page, page.evaluate("window.rewindPlayback().recapAt") - .5)
    # Paused, so the summary cannot arrive mid-check on a busy machine.
    if page.evaluate("window.rewindPlayback().playing"):
        page.locator("#play").click()
    page.wait_for_timeout(100)
    total = len(data["identities"]["systems"])
    more = page.locator("#access-more")
    assert more.is_visible() and more.inner_text() == "See All" and more.get_attribute("aria-label") == f"See all {total} systems and places", more.inner_text()
    aside = page.locator("aside").bounding_box()
    box = more.bounding_box()
    assert box["x"] + box["width"] <= aside["x"] + aside["width"] + .5
    more.click()
    page.wait_for_timeout(50)
    assert page.locator("#access-pop .access-pill").count() == total
    box = page.locator("#access-pop").bounding_box()
    assert box["y"] + box["height"] <= aside["y"] and box["x"] >= 15, box
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    # The phone panel: every system, one line for "as you", and Escape gives focus back.
    snap = page.evaluate("window.rewindSnapshot()")
    assert 0 < snap["asYou"] <= snap["finalAsYou"], snap["asYou"]
    assert page.locator("#access-pop-you").inner_text() == as_you_line(snap["asYou"])
    assert "identit" not in page.locator("#access-pop").inner_text().lower()
    page.keyboard.press("Escape")
    assert page.locator("#access-pop").is_hidden()
    assert page.evaluate("document.activeElement.id") == "access-more", "Escape gives focus back to See All"
    # The systems counter is not a button on phones either.
    page.locator("#systems-count").click()
    page.wait_for_timeout(50)
    assert page.locator("#access-pop").is_hidden()
    page.close()
    # About with every section open, and the landing.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri())
    wait_ready(page)
    assert_no_banned(visible_text(page), "landing")
    # The ground is the grid only, with no star dust or dot rings.
    assert page.evaluate("window.rewindSnapshot().dotRings") == []
    page.locator("#about-button").click()
    page.evaluate("document.querySelectorAll('#about details').forEach(d=>d.open=true)")
    assert_no_banned(page.locator("#about").inner_text(), "about")
    page.locator("#close-about").click()
    # Assets: the Lines cards have pictures, and kinds of pictures move differently.
    page.locator("#assets-button").click()
    assert_no_banned(page.locator("#assets").inner_text(), "assets")
    for art in page.locator("#assets .m-draw .asset-art svg, #assets .m-packet .asset-art svg").all():
        box = art.bounding_box()
        assert box["width"] >= 60 and box["height"] >= 40
    names = page.evaluate("""() => [...new Set([...document.querySelectorAll('#assets *')]
        .map(el=>getComputedStyle(el).animationName).filter(n=>n&&n!=='none'))]""")
    assert len(names) >= 12, names
    page.close()
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#assets-button").click()
    assert page.evaluate("""() => [...document.querySelectorAll('#assets *')]
        .every(el=>getComputedStyle(el).animationName==='none')"""), "reduced motion stops the Assets motion"
    page.close()
    print("summary at four sizes, shares, the systems counter list beside the panel, whole access rows, banned words, Assets motion passed")


def check_story(browser, file):
    """Open Your Pack, between the replay and the card page. #story opens
    a sealed pack for your year, #recap skips it. Open My Pack (or a click anywhere,
    Space, Right) opens it; the cards deal at 0.7 s and flip by themselves in order,
    0.9 s apart; Show All flips the rest at once; See My Card closes it onto the card
    page; Skip and Escape close it at any point. Each card is hidden from screen readers
    until it flips, then carries its true label; the numbers and the proof line are
    the export's and the rules'; every card fits whole at six sizes, no text under 14 px."""
    import json, re
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    systems = data["identities"]["systemCount"]
    account = next(x for x in data["identities"]["list"] if x["kind"] == "account")
    # Three cards: your crew, the persona card in the middle, access.
    order = ["crew", "persona", "access"]
    for width, height in ((1440, 900), (1280, 800), (800, 600), (390, 844), (320, 568), (844, 390)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        story = page.evaluate("window.rewindStory()")
        assert story["open"] and story["cards"] == order, story
        assert story["state"] == "sealed" and story["flipped"] == 0 and story["index"] == 0, story
        # The persona card carries the persona's own photo (embedded data), not pixel art.
        assert page.evaluate("""() => {const img=document.getElementById('story-photo'),P=RewindProfile,
            name=document.getElementById('story-persona-name').textContent,
            p=[...P.personas,P.original].find(x=>x.name===name),photos=JSON.parse(document.getElementById('persona-photos').textContent);
            return img.tagName==='IMG'&&img.getAttribute('src')===photos[P.photos[p.id]];}"""), "the persona card shows the persona's photo"  # The page paints the art on a clear ground (light tile)
        assert page.locator("#story").is_visible()
        assert page.locator("#story").get_attribute("aria-label"), "the story dialog has a name"
        # The card page waits underneath, out of reach until the story closes.
        assert page.locator(".shell").evaluate("el=>el.inert")
        assert page.locator("#story-progress, #story-back, .story-card, #story-identities, #story-access, #story-persona, #story-reasons").count() == 0, \
            "the old story cards are gone"
        assert page.locator(".pcard-identities").count() == 0, "no Identities card"
        # Sealed: the pack for your year, its heading focused and announced.
        assert page.evaluate("document.activeElement.id") == "pack-heading", (width, page.evaluate("document.activeElement.id"))
        heading = page.locator("#pack-heading").text_content()
        # The heading names the year and how many cards are inside (copy not pinned).
        assert re.search(r"\b3\b", heading), heading
        assert page.locator("#story-live").text_content() == heading
        # Always "year" (as in older versions), whatever the history spans.
        assert page.locator("#intro-title").text_content().strip() == "Your year in agents."
        assert page.locator("#pack-year").text_content().strip() == "Your year in agents"
        assert heading.startswith("Your year in agents. Rewind Pack"), heading
        assert re.search(r"\b3\b", page.locator("#pack-count").text_content())
        assert page.locator("#pack").get_attribute("aria-hidden") == "true"
        assert page.locator("#pack-mark svg").count() == 1, "the pack carries the official logo"
        # One button whose words change with each state (sealed, opening, open).
        words = [page.locator("#story-next").inner_text().strip()]
        assert words[0] and page.locator("#story-hint").text_content().strip()
        pack, stage = page.locator("#pack").bounding_box(), page.locator("#story-stage").bounding_box()
        assert pack["y"] >= stage["y"] - 1 and pack["y"] + pack["height"] <= stage["y"] + stage["height"] + 1, (width, pack, stage)
        assert pack["x"] >= 0 and pack["x"] + pack["width"] <= width + .5, (width, pack)
        cards = pack_cards(page)
        assert [c["card"] for c in cards] == order, cards
        assert all(c["hidden"] == "true" and c["label"] is None and not c["flipped"] for c in cards), cards
        assert [c["holo"] for c in cards] == [False, True, False], "the personality is the one persona card, in the middle"
        small = page.evaluate(SMALL_TEXT, "#story *")
        assert not small, (width, "sealed", small)
        page.screenshot(path=str(ROOT / f"out/browser-pack-sealed-{width}x{height}.png"))
        # Open My Pack: the pack opens and the cards flip by themselves, in order.
        page.locator("#story-next").click()
        state = page.evaluate("window.rewindStory()")
        assert state["state"] == "opening" and state["flipped"] == 0, state
        words.append(page.locator("#story-next").inner_text().strip())
        flipped = wait_pack_open(page)
        assert flipped == order, (width, "flip order", flipped)
        persona, reasons, labels = story_labels(page, data)
        state = page.evaluate("window.rewindStory()")
        assert state["state"] == "open" and state["flipped"] == 3 and state["index"] == 2, state
        assert 2 <= len(reasons) <= 3 and reasons == state["reasons"], reasons
        words.append(page.locator("#story-next").inner_text().strip())
        assert all(words) and len(set(words)) == 3, ("one label per state", words)
        assert words[-1] == "Share My Card", ("the pack ends on Share My Card", words)
        page.wait_for_timeout(900)  # the last flip settles
        assert page.evaluate("document.activeElement.id") == "story-next", "See My Card takes focus"
        # Flipped, each card is read by its true label, and the last one is announced.
        cards = pack_cards(page)
        for c in cards:
            assert c["flipped"] and c["hidden"] is None and says(c["label"], labels[c["card"]]), (c, labels[c["card"]])
        assert cards[-1]["label"] in page.locator("#story-live").text_content(), "the last card is announced"
        # Every card whole, on one screen, nothing sideways, readable type.
        fit = page.evaluate(STORY_FIT)
        assert not fit["bad"] and fit["sw"] <= fit["iw"], (width, height, fit)
        small = page.evaluate(SMALL_TEXT, "#story *")
        assert not small, (width, "open", small)
        # The cards never sit on each other.
        for i, a in enumerate(cards):
            for b in cards[i + 1:]:
                assert not boxes_meet({k: a[k] for k in "xywh"} | {"width": a["w"] - 1, "height": a["h"] - 1},
                                      {k: b[k] for k in "xywh"} | {"width": b["w"] - 1, "height": b["h"] - 1}), (width, a["card"], b["card"])
        # The numbers are the export's; the personality, tagline and proof
        # line are the rules' own (profile.js).
        face = lambda card, sel: page.locator(f".pcard-{card} .pcard-face {sel}")
        # Numbers count up as a card flips; they settle on the export's value (data-n).
        for _ in range(60):
            if page.evaluate("[...document.querySelectorAll('.pcard-number')].every(n=>!n.dataset.n||n.textContent===n.dataset.n)"):
                break
            page.wait_for_timeout(50)
        assert face("access", ".pcard-number").inner_text() == f"{systems:,}"
        # The Access card back: how many acted as you, then every system with how agents
        # got in (e.g. "Connector, Command line") and how many used it, the export's numbers.
        back = page.locator(".pcard-access .pcard-back")
        assert back.locator(".pcard-info-title").text_content() == ("Your System" if systems == 1 else "Your Systems")
        assert back.locator(".pcard-you").text_content() == as_you_line(account["agents"])
        rows = page.evaluate("""() => [...document.querySelectorAll('.pcard-access .pcard-list-row')].map(r=>
            [r.querySelector('.pcard-list-name > span').textContent,r.querySelector('.pcard-list-name small')?.textContent||'',r.querySelector('b').textContent])""")
        counted = {SHOWN_NAME.get(k, k): v["agents"] for k, v in data["identities"]["systems"].items() if v["counted"]}
        assert len(rows) == systems and {n: int(c.replace(",", "")) for n, _, c in rows} == counted, (rows, counted)
        assert all(detail for _, detail, _ in rows) and any(", " in detail for _, detail, _ in rows), rows
        recap_rows = page.evaluate("""() => [...document.querySelectorAll('#recap-access-bars .recap-row')].map(r=>
            [r.querySelector('.recap-row-name > span').textContent,r.querySelector('.recap-row-name small')?.textContent||''])""")
        assert [[n, d] for n, d, _ in rows] == recap_rows, ("the card back and the card page agree", rows, recap_rows)
        # The top named systems, at most four, as real logos.
        assert page.locator(".pcard-access .pcard-logo").count() == min(4, page.locator("#recap-access-bars .recap-row").count())
        assert page.locator("#story-persona-name").inner_text() == persona["name"]
        assert face("persona", ".pcard-line").inner_text() == persona["tagline"]
        assert page.locator(".pcard-persona .pcard-face :is(.poster-genre,.poster-kicker)").count() == 0, "no genre or Now showing"
        assert "Now showing" not in page.locator(".pcard-persona").inner_text()
        assert face("persona", ".pcard-rare").text_content().strip(), "the persona card says so"
        if persona.get("proof"):
            assert face("persona", ".pcard-proof").text_content().strip() == persona["proof"], persona["proof"]
        if persona["id"] == "switchboard":
            assert reasons[0]["fact"] == f"Your agents reached {systems} systems outside this computer", reasons
        # The photo is decoded, cover-fitted and spans the card's width on top.
        photo = page.locator("#story-photo").evaluate("""i=>{const r=i.getBoundingClientRect(),f=i.closest('.pcard-face').getBoundingClientRect();
            return {ok:i.complete&&i.naturalWidth>0,fit:getComputedStyle(i).objectFit,w:r.width,fw:f.width,top:r.top-f.top,h:r.height};}""")
        assert photo["ok"] and photo["fit"] == "cover" and abs(photo["w"] - photo["fw"]) < 3 and photo["top"] < 3 and photo["h"] >= 60, (width, height, photo)
        page.screenshot(path=str(ROOT / f"out/browser-pack-open-{width}x{height}.png"))
        assert_no_banned(page.locator("#story").inner_text(), f"story {width}x{height}")
        # A click on an open card turns it over and back, and never skips past the pack;
        # the open-state button then plays the card page in.
        holo = page.locator(".pcard.holo")
        holo.click()
        assert page.evaluate("window.rewindStory().open"), "a click on the open pack stays"
        assert holo.evaluate("c=>c.classList.contains('turned')"), "a click turns the card over"
        holo.click()
        assert not holo.evaluate("c=>c.classList.contains('turned')"), "a second click turns it back"
        # The pack's Share My Card always opens the share pop-up, from #story too.
        page.locator("#story-next").click()
        assert not page.evaluate("window.rewindStory().open")
        assert not page.locator("#story").is_visible() and page.locator("#recap").is_visible()
        assert not page.locator(".shell").evaluate("el=>el.inert")
        page.wait_for_timeout(100)
        assert page.locator("#share-dialog").evaluate("d=>d.open"), "Share My Card opens the share pop-up"
        close_share(page)
        page.wait_for_timeout(100)
        assert page.evaluate("document.activeElement.id") == "open-share"
        assert not errors, errors
        page.close()
    # A click anywhere, Space and Right open the pack; Show All flips every card at once;
    # Skip and Escape close the story whatever its state.
    for width, height in ((1440, 900), (390, 844)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        stage = page.locator("#story-stage").bounding_box()
        page.mouse.click(stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2)
        assert page.evaluate("window.rewindStory().state") == "opening", "a click anywhere opens the pack"
        page.wait_for_timeout(200)
        assert page.evaluate("window.rewindStory().flipped") == 0
        page.locator("#story-next").click()
        state = page.evaluate("window.rewindStory()")
        assert state["state"] == "open" and state["flipped"] == 3, ("Show All", state)
        assert page.evaluate("[...document.querySelectorAll('#pack-cards .pcard')].every(c=>!c.hasAttribute('aria-hidden')&&c.getAttribute('aria-label'))")
        page.keyboard.press("Escape")
        assert not page.evaluate("window.rewindStory().open") and page.locator("#recap").is_visible()
        page.goto("about:blank")
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        page.keyboard.press("Space")
        assert page.evaluate("window.rewindStory().state") == "opening", "Space opens the pack"
        page.keyboard.press("ArrowRight")
        state = page.evaluate("window.rewindStory()")
        assert state["state"] == "open" and state["flipped"] == 3, ("Right shows all", state)
        page.keyboard.press("Escape")
        assert not page.evaluate("window.rewindStory().open")
        page.goto("about:blank")
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        page.keyboard.press("ArrowRight")
        assert page.evaluate("window.rewindStory().state") == "opening", "Right opens the pack"
        page.keyboard.press("Escape")
        assert not page.evaluate("window.rewindStory().open"), "Escape closes the story while it opens"
        page.goto("about:blank")
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        page.locator("#story-skip").click()
        assert not page.evaluate("window.rewindStory().open") and not page.locator("#story").is_visible()
        page.wait_for_timeout(100)
        assert page.evaluate("document.activeElement.id") == "finale-title"
        assert not errors, errors
        page.close()
    # The pack's own clock (fake time): dealt at 0.7 s, card i flips at 1.5 s + 0.9 s * i,
    # and the pack is open with the last flip (three cards, so open at 3.3 s).
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.clock.install()
    page.goto(file.as_uri() + "#story")
    page.clock.run_for(2500)
    assert page.evaluate("window.rewindStory().state") == "sealed"
    page.locator("#story-next").click()
    clock = 0
    for at, stage, flipped in ((650, "opening", []), (750, "dealt", []), (1450, "dealt", []),
                               (1550, "dealt", ["crew"]), (2350, "dealt", ["crew"]), (2450, "dealt", ["crew", "persona"]),
                               (3250, "dealt", ["crew", "persona"]), (3350, "open", order)):
        page.clock.run_for(at - clock)
        clock = at
        got = page.evaluate("""() => ({stage:document.getElementById('story-stage').dataset.state,state:window.rewindStory().state,
            flipped:[...document.querySelectorAll('#pack-cards .pcard.flipped')].map(c=>c.dataset.card)})""")
        assert got["stage"] == stage and sorted(got["flipped"]) == sorted(flipped), (at, got)
        assert got["state"] == ("open" if stage == "open" else "opening"), (at, got)
        if flipped:
            assert page.locator("#story-live").text_content().startswith(f"Card {len(flipped)} of 3. "), (at, "each flip is announced")
    page.close()
    # #recap goes straight to the card page; the story stays closed.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    assert not page.evaluate("window.rewindStory().open") and not page.locator("#story").is_visible()
    assert page.locator("#recap").is_visible()
    # A hash visit never opens Share My Card by itself.
    page.wait_for_timeout(3500)
    assert not page.locator("#share-dialog").evaluate("d=>d.open"), "#recap never opens Share My Card"
    # Playing into the end: the map, then the story, open at the start of the summary, the card page
    # waits unseen beneath it, and closing it plays the card page in. Every visit starts
    # with a sealed pack, and closing mid-way stops the flips.
    for visit in (1, 2):
        page.locator("#again").click()
        seek(page, page.evaluate("window.rewindPlayback().recapAt") - .4)
        page.wait_for_timeout(100)
        if not page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        for _ in range(60):
            if page.evaluate("window.rewindPlayback().map"):
                break
            page.wait_for_timeout(50)
        assert page.evaluate("window.rewindPlayback().map")
        skip_map(page)
        assert page.evaluate("window.rewindPlayback().story")
        assert page.locator(".recap-content").evaluate("el=>Number(el.style.opacity)") == 0
        page.wait_for_timeout(300)
        assert page.evaluate("window.rewindPlayback().position") == page.evaluate("window.rewindPlayback().recapAt")
        state = page.evaluate("window.rewindStory()")
        assert state["state"] == "sealed" and state["flipped"] == 0, (visit, state)
        assert all(c["hidden"] == "true" and c["label"] is None for c in pack_cards(page)), (visit, "a fresh pack")
        if visit == 1:
            page.locator("#story-next").click()
            for _ in range(80):
                if page.evaluate("window.rewindStory().flipped"):
                    break
                page.wait_for_timeout(50)
            count = page.evaluate("window.rewindStory().flipped")
            assert 1 <= count < 3, count
            page.keyboard.press("Escape")
            page.wait_for_timeout(2200)
            assert page.evaluate("window.rewindStory().flipped") == count, "closing the story stops the flips"
        else:
            page.keyboard.press("Escape")
        # Straight to Share My Card, over the finished card page.
        page.wait_for_function("() => document.getElementById('share-dialog').open", timeout=1500)
        assert page.evaluate("window.rewindPlayback().finished"), (visit, "the card page is already finished under the share card")
        assert page.locator(".recap-content").evaluate("el=>Number(el.style.opacity)") == 1
        # Each played run ends with Share My Card open, once; Escape on visit 1
        # and the X on visit 2 land on the card page.
        assert page.locator("#share-dialog").evaluate("d=>d.open&&d.matches(':modal')"), (visit, "the end of the run opens Share My Card")
        if visit == 1:
            page.keyboard.press("Escape")
        else:
            page.locator("#close-share").click()
        assert not page.locator("#share-dialog").evaluate("d=>d.open") and page.locator("#recap").is_visible(), visit
        page.wait_for_function("() => document.activeElement && document.activeElement.id === 'open-share'", timeout=2000)
        page.wait_for_timeout(600)
        assert not page.locator("#share-dialog").evaluate("d=>d.open"), (visit, "it opens once per play")
    page.close()
    # Reduced motion: Open My Pack shows every card at once, still; nothing animates.
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto(file.as_uri() + "#story")
    wait_ready(page)
    assert page.evaluate("""() => [...document.querySelectorAll('#story *')]
        .every(el=>getComputedStyle(el).animationName==='none')"""), "reduced motion stops the story motion"
    page.locator("#story-next").click()
    state = page.evaluate("window.rewindStory()")
    assert state["state"] == "open" and state["flipped"] == 3, state
    assert page.locator(".pcard-access .pcard-number").inner_text() == f"{systems:,}"
    assert page.evaluate("""() => [...document.querySelectorAll('#story *')].every(el=>{const cs=getComputedStyle(el);
        return cs.animationName==='none'&&cs.transitionDuration.split(',').every(d=>parseFloat(d)===0);})"""), "no motion at all"
    assert page.locator("#story-photo").evaluate("i=>i.complete&&i.naturalWidth>0"), "reduced motion shows the still photo"
    page.close()
    # 800x600, one column: Share My Card is on the first screen of the card page, and
    # Save My Card is in its pop-up.
    page = browser.new_page(viewport={"width": 800, "height": 600})
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    page.wait_for_timeout(1500)
    box = page.locator("#open-share").bounding_box()
    assert box and box["y"] + box["height"] <= 600, box
    open_share(page)
    page.locator("#save-card").scroll_into_view_if_needed()
    box = page.locator("#save-card").bounding_box()
    assert box and box["y"] >= 0 and box["y"] + box["height"] <= 600, box
    page.close()
    print("Open your pack: sealed, opening and open at six sizes, flip order and timing, card labels, "
          "click, Space, Right, Show All, Skip, Escape, #story, #recap, a fresh pack each visit, reduced motion passed")


def check_card_page(browser, file):
    """The card page is one column. The details are tabs: one panel at a
    time, right under the tabs, one tab stop, arrows, Home and End, and tabs with no
    data leave the list. Watch Again and Share My Card sit in a sticky bar that never
    covers the page. Share My Card opens the share card in a modal pop-up that replays
    the persona flip and ends on the same card; its Close button, Escape and the backdrop
    close it, and focus goes back to Share My Card."""
    import re
    for width, height in ((1440, 900), (1280, 800), (800, 600), (390, 844), (320, 568), (844, 390)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri() + "#recap")
        wait_ready(page)
        page.wait_for_timeout(3200)
        tabs = page.locator("#finale-tabs")
        assert tabs.get_attribute("role") == "tablist" and tabs.get_attribute("aria-label") == "Details"
        assert_tab(page, "recap-access-title")
        # Each tab shows its own panel, right under the tab list.
        for tab in TABS:
            page.locator("#" + tab).click()
            assert_tab(page, tab)
            assert page.evaluate("document.activeElement.id") == tab
            panel = page.locator("#" + page.locator("#" + tab).get_attribute("aria-controls"))
            below, box = tabs.bounding_box(), panel.bounding_box()
            if tabs.get_attribute("aria-orientation") == "vertical":
                # Wide screens: a side rail, the panel to its right, scrolling inside its box.
                gap = box["x"] - (below["x"] + below["width"])
                assert gap >= 0, (width, tab, "the panel opens beside the rail", gap)
                assert panel.evaluate("el=>getComputedStyle(el).overflowY") == "auto", (width, tab, "the panel scrolls inside")
            else:
                gap = box["y"] - (below["y"] + below["height"])
                assert gap >= 0, (width, tab, "the panel opens under the tabs", gap)
            assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, tab, box)
        # The keyboard: arrows move and wrap, Home and End jump, focus follows, and the
        # list is one tab stop: Tab from the selected tab goes into its panel.
        page.locator("#recap-access-title").click()
        for key, expected in (("ArrowRight", "recap-models-toggle"), ("ArrowLeft", "recap-access-title"),
                              ("ArrowLeft", "storage-toggle"), ("ArrowRight", "recap-access-title"),
                              ("End", "storage-toggle"), ("Home", "recap-access-title"),
                              ("ArrowRight", "recap-models-toggle"), ("ArrowRight", "level-toggle")):
            page.keyboard.press(key)
            assert page.evaluate("document.activeElement.id") == expected, (width, key, expected)
            assert_tab(page, expected)
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "level-panel", "Tab goes from the tab into its panel"
        # Watch Again and Share My Card: big, in the sticky bar, uncovered at the top and
        # at the bottom of the page, and the bar never sits on the last line.
        assert page.locator("#again").inner_text().strip() and page.locator("#open-share").inner_text().strip()
        assert page.locator("#open-share").get_attribute("aria-haspopup") == "dialog"
        assert page.locator("#open-share").get_attribute("aria-controls") == "share-dialog"
        assert page.locator(".finale-actions").evaluate("el=>getComputedStyle(el).position") == "sticky"
        for end in ("0", "el.scrollHeight"):
            page.locator("#recap").evaluate(f"el=>el.scrollTop={end}")
            page.wait_for_timeout(100)
            for selector in ("#again", "#open-share"):
                box = page.locator(selector).bounding_box()
                assert box["height"] >= 44, (width, selector, "a full touch target", box)
                assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, end, selector, box)
                assert box["y"] >= 0 and box["y"] + box["height"] <= height + .5, (width, end, selector, box)
                assert page.locator(selector).evaluate("""el => {const r=el.getBoundingClientRect();
                    return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));}"""), (width, end, selector, "covered")
        # The Cyera line sits on the button row; on desktop it is centred on the buttons.
        line, bar = page.locator(".product-line").bounding_box(), page.locator(".finale-actions").bounding_box()
        assert bar["y"] - 1 <= line["y"] and line["y"] + line["height"] <= bar["y"] + bar["height"] + 1, (width, "the line sits in the bar", line, bar)
        if width > 720:
            again = page.locator("#again").bounding_box()
            assert abs((line["y"] + line["height"] / 2) - (again["y"] + again["height"] / 2)) <= 2, (width, "the line is level with the buttons", line, again)
        page.locator("#recap").evaluate("el=>el.scrollTop=0")
        # The share pop-up: modal, inside the screen, readable, and the persona tile
        # flips in again as it opens, ending on the same card.
        # The still face, as most frames show it (the corner ring steps now and then).
        # The card settles once the replay's tail has played out; sample it only then.
        page.wait_for_function("()=>{const p=window.rewindPlayback();return p.finished&&p.position>=p.duration}", timeout=15000)
        page.wait_for_timeout(300)
        # The emblem may loop its frames, so the settled card is any frame of one loop.
        frames = []
        for _ in range(24):
            frames.append(page.locator("#share-card").evaluate("c=>c.toDataURL()"))
            page.wait_for_timeout(80)
        settled = set(frames)
        open_share(page)
        assert page.locator("#share-dialog").evaluate("d=>d.contains(document.activeElement)"), "focus moves into the pop-up"
        page.wait_for_timeout(150)
        assert page.locator("#share-card").evaluate("c=>c.toDataURL()") not in settled, (width, "the persona tile flips in again")
        # The flip ends on the same card. The persona picture has animation frames, so the
        # comparison leaves out its tile (the portrait card's emblem box) and needs every
        # other pixel to match, once the card has stopped changing.
        same = """async ([a, b]) => {
            const load = u => new Promise(r => {const i = new Image(); i.onload = () => r(i); i.src = u;});
            const [x, y] = await Promise.all([load(a), load(b)]);
            const px = img => {const c = document.createElement("canvas"); c.width = img.width; c.height = img.height;
                const g = c.getContext("2d"); g.drawImage(img, 0, 0); g.clearRect(96, 200, 324, 324); return g.getImageData(0, 0, c.width, c.height).data;};
            const p = px(x), q = px(y);
            if (p.length !== q.length) return false;
            for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return false;
            return true;}"""
        before = next(iter(settled))
        last, steady = None, 0
        for _ in range(60):
            now = page.locator("#share-card").evaluate("c=>c.toDataURL()")
            steady = steady + 1 if now == last else 0
            last = now
            if steady >= 4 and page.evaluate(same, [before, now]):
                break
            page.wait_for_timeout(100)
        assert page.evaluate(same, [before, last]), (width, "the flip ends on the same card")
        box = page.locator("#share-dialog").bounding_box()
        assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= width + .5 and box["y"] + box["height"] <= height + .5, (width, box)
        assert page.locator("#share-dialog").evaluate("d=>d.scrollWidth<=d.clientWidth+1"), (width, "the pop-up scrolls sideways")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        small = page.evaluate(SMALL_TEXT, "#share-dialog *")
        assert not small, (width, small)
        page.screenshot(path=str(ROOT / f"out/browser-share-dialog-{width}x{height}.png"))
        # Close, Escape and the backdrop each close it; focus goes back to Share My Card.
        for how in ("button", "escape", "backdrop"):
            if how != "button":
                open_share(page)
            if how == "button":
                page.locator("#close-share").click()
            elif how == "escape":
                page.keyboard.press("Escape")
            else:
                page.mouse.click(4, 4)
            assert not page.locator("#share-dialog").evaluate("d=>d.open"), (width, how)
            page.wait_for_timeout(50)
            assert page.evaluate("document.activeElement.id") == "open-share", (width, how)
        assert page.locator("#recap").is_visible() and not page.evaluate("window.rewindStory().open")
        assert not errors, errors
        page.close()
    # Reduced motion: the pop-up opens on the still card, no flip.
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    page.wait_for_timeout(300)
    settled = page.locator("#share-card").evaluate("c=>c.toDataURL()")
    open_share(page)
    page.wait_for_timeout(150)
    assert page.locator("#share-card").evaluate("c=>c.toDataURL()") == settled, "no flip under reduced motion"
    page.close()
    # Tabs with no data leave the list: a history that reached no systems.
    # The arrows skip the hidden tab, and the pack holds the one personality card.
    data = {
        "version": 1, "demo": True, "start": 0, "end": 600, "issues": {}, "usageNote": "", "links": [],
        "sessions": [
            {"id": name, "harness": "claude", "start": at, "end": 600,
             "events": [{"at": at, "kind": "usage", "model": "example", "input": 1000, "output": 100},
                        {"at": 600, "kind": "usage", "model": "example", "input": 1000, "output": 100}]}
            for name, at in (("first", 0), ("second", 120))],
    }
    fixture = ROOT / "out/browser-no-systems.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(fixture.as_uri() + "#recap")
    wait_ready(page)
    state = assert_tab(page, "recap-models-toggle")
    assert [t["id"] for t in state if t["shown"]] == ["recap-models-toggle", "level-toggle", "storage-toggle"], state
    page.locator("#recap-models-toggle").focus()
    for key, expected in (("ArrowLeft", "storage-toggle"), ("ArrowRight", "recap-models-toggle"),
                          ("End", "storage-toggle"), ("Home", "recap-models-toggle"), ("ArrowRight", "level-toggle")):
        page.keyboard.press(key)
        assert page.evaluate("document.activeElement.id") == expected, (key, expected)
        assert_tab(page, expected)
    page.goto("about:blank")
    page.goto(fixture.as_uri() + "#story")
    wait_ready(page)
    story = page.evaluate("window.rewindStory()")
    assert story["cards"] == ["crew", "persona"] and story["state"] == "sealed", story
    # Even ten minutes of history says "year" (the dates stay factual).
    assert page.locator("#pack-year").text_content().strip() == "Your year in agents", page.locator("#pack-year").text_content()
    assert "week" not in page.locator("#pack-heading").text_content() and "year" in page.locator("#pack-heading").text_content()
    assert re.search(r"\b2 cards\b", page.locator("#pack-count").text_content())
    assert re.search(r"\b2 cards\b", page.locator("#pack-heading").text_content())
    assert page.locator("#pack-cards").get_attribute("data-n") == "2"
    page.locator("#story-next").click()
    wait_pack_open(page, 3000)
    page.wait_for_timeout(900)
    fit = page.evaluate(STORY_FIT)
    assert not fit["bad"], fit
    page.locator("#story-next").click()
    assert not page.evaluate("window.rewindStory().open")
    assert not errors, errors
    page.close()
    print("Card page: tabs (one panel, arrows, Home, End, one tab stop, empty tabs hidden), sticky Watch Again and "
          "Share My Card, the share pop-up (modal, flip replay, Close, Escape, backdrop, focus back) passed")


UNNAMED_NOTE = "Connectors you added in Claude. Rewind cannot read their names."


# Salmon (#ff978b, the old --lime) is gone everywhere; checks assert it never comes back.
LIME, BLACK, OFFWHITE = "rgb(255, 151, 139)", "rgb(22, 9, 35)", "rgb(251, 251, 251)"


def boxes_meet(a, b):
    return a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"] and \
        a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]


CLAY_RGB, LILAC_RGB, STONE_RGB, DEEP_PURPLE_RGB = "rgb(212, 210, 200)", "rgb(210, 142, 255)", "rgb(120, 119, 113)", "rgb(68, 19, 99)"


def assert_dark_steps(page, width):
    """Four Black step cards with a 1 px Clay edge and 15 px
    corners, Lilac step numbers 01 to 04 (never a second "03"), a Lilac help badge,
    Lilac line icons, Offwhite Medium captions, and no "week" anywhere on the opening."""
    cards = page.evaluate("""() => [...document.querySelectorAll('.intro-process .step')].map(e=>{
        const c=getComputedStyle(e),n=e.querySelector('.step-num'),h=e.querySelector('.step-help'),
          cap=e.querySelector('.step-caption'),art=e.querySelector('.process-art');
        return {bg:c.backgroundColor,border:c.borderTopColor,bw:c.borderTopWidth,radius:c.borderTopLeftRadius,
          num:n&&n.textContent.trim(),numColor:n&&getComputedStyle(n).color,
          help:getComputedStyle(h).borderTopColor,helpText:getComputedStyle(h).color,
          cap:getComputedStyle(cap).color,capWeight:getComputedStyle(cap).fontWeight,capSize:parseFloat(getComputedStyle(cap).fontSize),
          art:getComputedStyle(art).color,image:c.backgroundImage};})""")
    assert [c["num"] for c in cards] == ["01", "02", "03", "04"], (width, [c["num"] for c in cards])
    for c in cards:
        assert c["bg"] == BLACK and c["border"] == CLAY_RGB and c["bw"] == "1px" and c["radius"] == "15px", (width, c)
        assert c["numColor"] == LILAC_RGB and c["help"] == LILAC_RGB and c["helpText"] == LILAC_RGB and c["art"] == LILAC_RGB, (width, c)
        assert c["cap"] == OFFWHITE and c["capWeight"] == "500" and c["capSize"] >= 14, (width, c)
        # The two dashed Lilac lines are drawn in the card's background.
        assert c["image"].count("repeating-linear-gradient") == 2 and "210, 142, 255" in c["image"], (width, c["image"])
    assert "week" not in page.locator("#intro").inner_text().lower(), width


def assert_landing_foot(page, width, height):
    """Play sits alone in its bordered box; the dates and length sit
    bottom left and the privacy line bottom right, or stacked and centred on phones."""
    assert page.evaluate("""() => [...document.querySelector('.intro-actions').children].map(c=>c.id||c.className).join(' ')""") == "start"
    assert page.evaluate("""() => [...document.querySelector('.intro-foot').children].map(c=>c.id||c.className).join(' ')""") == "intro-range intro-privacy"
    start, foot = page.locator("#start").bounding_box(), page.locator(".intro-foot").bounding_box()
    dates, privacy = page.locator("#intro-range").bounding_box(), page.locator(".intro-privacy").bounding_box()
    assert foot["y"] >= start["y"] + start["height"] - 1, (width, "the dates and privacy line sit under Play", start, foot)
    for name, box in (("foot", foot), ("dates", dates), ("privacy", privacy)):
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, name, box)
        assert box["y"] >= 0 and box["y"] + box["height"] <= height + .5, (width, name, box)
    align = page.evaluate("""() => [getComputedStyle(document.getElementById('intro-range')).textAlign,
        getComputedStyle(document.querySelector('.intro-privacy')).textAlign]""")
    if width > 720:
        # One bottom line: the dates on the left, the privacy line on the right.
        assert dates["y"] < privacy["y"] + privacy["height"] and privacy["y"] < dates["y"] + dates["height"], (width, dates, privacy)
        assert dates["x"] + dates["width"] <= privacy["x"] + 1, (width, "the dates run into the privacy line")
        assert dates["x"] - foot["x"] <= 24 and foot["x"] + foot["width"] - (privacy["x"] + privacy["width"]) <= 24, (width, foot, dates, privacy)
        assert align == ["left", "right"], (width, align)
    else:
        assert privacy["y"] >= dates["y"] + dates["height"] - 1, (width, "stacked on phones", dates, privacy)
        for name, box in (("dates", dates), ("privacy", privacy)):
            assert abs(box["x"] + box["width"] / 2 - width / 2) <= 2, (width, name, "centred", box)
        assert align == ["center", "center"], (width, align)
    # Play My Rewind is a Black rectangle (12 px corners) with a white
    # rounded-square play icon and an 18 px Offwhite label.
    look = page.locator("#start").evaluate("""el => {const cs=getComputedStyle(el),d=el.querySelector('.start-disc'),dr=d.getBoundingClientRect();
        return {bg:cs.backgroundColor,radius:parseFloat(cs.borderTopLeftRadius),h:el.getBoundingClientRect().height,
          disc:dr.width,discBg:getComputedStyle(d).backgroundColor,discR:parseFloat(getComputedStyle(d).borderTopLeftRadius),
          label:parseFloat(getComputedStyle(el.querySelector('.start-label')).fontSize),color:getComputedStyle(el.querySelector('.start-label')).color};}""")
    assert look["bg"] == BLACK and look["radius"] == 12 and look["h"] >= 44, (width, look)
    assert look["discBg"] == OFFWHITE and look["discR"] == 8 and 30 <= look["disc"] <= 44, (width, look)
    assert look["label"] == 18 and look["color"] == OFFWHITE, (width, look)


def check_round5b(browser, file):
    """The landing reads headline (one line on
    desktop), steps, Play in its box, then the dates and privacy line at the bottom,
    and no step note covers the headline or Play; the counters panel says what each
    block means; the pack has no dot-ring hero, the Cyera mark is the official logo and
    product marks are real logos; every persona's card fits with readable lines;
    the level reads large in its tab; and no Details tab is Lime."""
    import re
    sizes = ((1440, 900), (1280, 800), (800, 600), (390, 844))
    for width, height in sizes:
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri())
        wait_ready(page)
        # The landing order, in the DOM (reading order) and on screen, top to bottom.
        order = ["#intro-title", ".intro-process", "#start", "#intro-range", ".intro-privacy"]
        assert page.evaluate("""sel => sel.every((s,i)=>!i||(document.querySelector(sel[i-1])
            .compareDocumentPosition(document.querySelector(s))&Node.DOCUMENT_POSITION_FOLLOWING))""", order), "landing DOM order"
        boxes = [page.locator(s).bounding_box() for s in order]
        for name, box in zip(order, boxes):
            assert box and box["y"] >= 0 and box["y"] + box["height"] <= height + .5, (width, name, box)
            assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, name, box)
        stack = list(zip(order[:3], boxes[:3])) + [(".intro-foot", page.locator(".intro-foot").bounding_box())]
        for (na, a), (nb, b) in zip(stack, stack[1:]):
            assert b["y"] >= a["y"] + a["height"] - 1, (width, na, nb, "landing order or overlap")
        assert_landing_foot(page, width, height)
        assert_dark_steps(page, width)
        # The headline is one line on desktop, never clipped.
        title = page.locator("#intro-title")
        assert title.inner_text().strip() == "Your year in agents.", title.inner_text()
        assert page.locator("#intro-title br").count() == 0
        lines = title.evaluate("el=>Math.round(el.getBoundingClientRect().height/parseFloat(getComputedStyle(el).lineHeight))")
        assert title.evaluate("el=>el.scrollWidth<=el.clientWidth+1"), (width, "the headline is cut")
        if width > 720:
            assert lines == 1, (width, "one-line headline", lines)
        # Round 5b QA: real air under the headline at every size, short screens too.
        assert boxes[1]["y"] - (boxes[0]["y"] + boxes[0]["height"]) >= 24, (width, "air under the headline")
        page.locator("#how-it-works").scroll_into_view_if_needed()
        assert page.locator("#how-it-works").is_visible()
        headline, play = page.locator("#intro-title").bounding_box(), page.locator("#start").bounding_box()
        for i in range(4):
            page.locator(".intro-process .step").nth(i).click()
            pop = page.locator(f"#step-pop-{i + 1}")
            assert pop.is_visible(), (width, i)
            box = pop.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, i, box)
            assert box["y"] >= 0 and box["y"] + box["height"] <= height + .5, (width, i, box)
            assert not boxes_meet(box, headline), (width, i, "a step note covers the headline")
            assert not boxes_meet(box, play), (width, i, "a step note covers Play")
            page.keyboard.press("Escape")
            assert pop.is_hidden()
        # A tap on an open note closes it (it may sit over the other steps).
        page.locator(".intro-process .step").first.click()
        page.locator("#step-pop-1").click()
        assert page.locator("#step-pop-1").is_hidden()
        # The counters panel: a plain line for systems reached and for what was accessed.
        page.locator("#start").click()
        seek(page, page.evaluate("window.rewindPlayback().recapAt") - .5)
        page.wait_for_timeout(100)
        assert page.locator("aside .access-unit").count() == 0, "the Used by header became a plain line"
        if width >= 1051:
            assert page.locator("#systems-note").inner_text() == "Reached outside this computer."
            assert page.locator("#access-note").inner_text() == "How many agents and sub-agents used each."
            for sel in ("#systems-note", "#access-note"):
                assert page.locator(sel).is_visible(), (width, sel)
            sizes_px = page.evaluate("""() => ({label:parseFloat(getComputedStyle(document.querySelector('#agents-label')).fontSize),
                value:parseFloat(getComputedStyle(document.getElementById('sessions')).fontSize),
                row:parseFloat(getComputedStyle(document.querySelector('#access-bars .access-pill')).height)})""")
            # 15 px counter labels; never under 14 px.
            assert sizes_px["label"] >= 15 and sizes_px["value"] >= 46 and sizes_px["row"] >= 40, (width, sizes_px)
            # Whole rows, and at least two of them on these desktops.
            assert page.locator("#access-bars .access-pill").count() >= 2, width
        aside = page.locator("aside").bounding_box()
        for row in page.locator("#access-bars .access-pill").all():
            box = row.bounding_box()
            if box and box["height"]:
                assert box["y"] + box["height"] <= aside["y"] + aside["height"] + .5, (width, "access row clipped")
        # Round 5b QA: panel rows drop the channel word, so system names are never cut.
        if width >= 721:
            assert page.evaluate("""() => [...document.querySelectorAll('#access-bars .access-channel')]
                .every(n=>getComputedStyle(n).display==='none')"""), (width, "panel rows show the channel")
            cut = page.evaluate("""() => [...document.querySelectorAll('#access-bars .access-name')]
                .filter(n=>n.getClientRects().length&&n.scrollWidth>n.clientWidth+1).map(n=>n.textContent)""")
            assert not cut, (width, "system name truncated", cut)
        assert not errors, errors
        page.close()
    # The pack: no dot ring as a hero, the official Cyera logo, real product logos, and
    # never an empty-looking card.
    for width, height in sizes:
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        assert page.locator("#story .dot-ring, #story .story-ring").count() == 0, "no dot-ring hero behind the cards"
        for mark in ("#story-brand", "#pack-mark"):
            assert page.evaluate("""sel => document.querySelector(sel+' svg').innerHTML===document.querySelector('header .brand svg').innerHTML""", mark), \
                (mark, "carries the official Cyera logo")
        page.locator("#story-next").click()
        wait_pack_open(page)
        page.wait_for_timeout(900)
        for card in page.evaluate("window.rewindStory().cards"):
            look = page.evaluate("""card => {const el=document.querySelector('.pcard-'+card+' .pcard-face');
                const shown=[...el.querySelectorAll('*')].filter(n=>n.getClientRects().length&&getComputedStyle(n).visibility!=='hidden'&&!n.closest('.sr-only'));
                const logos=[...el.querySelectorAll('.access-logo')].filter(n=>n.getClientRects().length)
                  .map(n=>({tag:n.tagName.toLowerCase(),paths:n.querySelectorAll('path,circle,rect,polygon').length,w:n.getBoundingClientRect().width}));
                return {text:el.innerText.trim().length,parts:shown.length,logos};}""", card)
            assert look["text"] > 12 and look["parts"] >= (6 if card == "persona" else 3), (width, card, look)
            for logo in look["logos"]:
                assert logo["tag"] == "svg" and logo["paths"] >= 1 and logo["w"] >= 14, (width, card, logo)
        if width >= 1280:
            # Desktop: the number cards show their top rows and logos.
            assert page.locator(".pcard-access .pcard-logo:visible").count() >= 1, width
        page.close()
    # Every persona's persona card fits each size, with readable lines (reduced motion:
    # the same open pack, without waiting for the flips).
    for persona_id in rewind.PERSONAS:
        forced = ROOT / f"out/browser-r5b-{persona_id}.html"
        rewind.write_html(rewind.demo_data(persona_id), forced)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        for width, height in sizes:
            page.set_viewport_size({"width": width, "height": height})
            page.goto("about:blank")
            page.goto(forced.as_uri() + "#story")
            wait_ready(page)
            page.locator("#story-next").click()
            assert page.evaluate("window.rewindStory().state") == "open"
            fit = page.evaluate(STORY_FIT)
            assert not fit["bad"] and fit["sw"] <= fit["iw"], (persona_id, width, fit)
            got = page.evaluate("""() => {const el=document.querySelector('.pcard.holo .pcard-face');
                const px=s=>[...el.querySelectorAll(s)].filter(n=>n.getClientRects().length).map(n=>parseFloat(getComputedStyle(n).fontSize));
                const em=document.getElementById('story-photo');
                return {lines:px('.pcard-line'),star:px('.pcard-star, .pcard-proof'),name:px('.persona-name'),kicker:px('.poster-kicker'),rare:px('.pcard-rare'),
                  emblem:em.getClientRects().length?em.getBoundingClientRect().width:null,
                  starText:[...el.querySelectorAll('.pcard-star, .pcard-proof')].map(n=>n.textContent)};}""")
            assert got["lines"] and all(v >= 14 for v in got["lines"]), (persona_id, width, got)
            assert all(v >= 14 for v in got["star"] + got["name"]), (persona_id, width, got)
            assert all(v >= 14 for v in got["kicker"] + got["rare"]), (persona_id, width, got)
            assert not any("Rule:" in t for t in got["starText"]), got["starText"]
            assert got["emblem"], (persona_id, width, "the photo shows")
            if (width, height) == (1440, 900):
                if page.locator(".pcard.holo .pcard-proof").count():
                    assert got["star"], (persona_id, "the proof line shows on desktop")
                page.screenshot(path=str(ROOT / f"out/browser-r5b-persona-{persona_id}.png"))
        page.close()
    # The card page: the tabs share one quiet look, and no Lime: Lime stays on
    # the persona name. Offwhite label, Whisper number, a Lilac edge on the selected tab.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    looks = []
    for tab in TABS:
        look = page.locator("#" + tab).evaluate("""el => {const cs=e=>getComputedStyle(e);const chip=el.querySelector('strong');
            return {bg:cs(el).backgroundColor,label:cs(el.querySelector('.tab-label')).color,edge:cs(el).borderTopColor,
              selected:el.getAttribute('aria-selected'),chip:chip&&!chip.hidden?[cs(chip).backgroundColor,cs(chip).color]:null};}""")
        assert look["bg"] != LIME and look["label"] != LIME, (tab, look)
        if look["chip"]:
            assert LIME not in look["chip"], (tab, look)
        looks.append(look)
    chosen = [(l["bg"], l["edge"]) for l in looks if l["selected"] == "true"]
    assert len(chosen) == 1 and all((l["bg"], l["edge"]) != chosen[0] for l in looks if l["selected"] != "true"), \
        ("the selected tab looks selected", looks)
    # The level in its tab reads large: 16 px and up, a picture beside each row.
    for width, height in sizes:
        page.set_viewport_size({"width": width, "height": height})
        page.locator("#level-toggle").click()
        assert_level_rows(page, width)
    assert page.locator("#storage-line").inner_text() == "History size, and a way to tidy it."
    page.close()
    # No storage rows: the Storage line promises only the tidy prompt.
    import json
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    data["storage"] = []
    fixture = ROOT / "out/browser-r5c-no-storage.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(fixture.as_uri() + "#recap")
    wait_ready(page)
    assert page.locator("#storage-line").inner_text() == "A prompt to tidy your agent history."
    assert page.locator("#storage-total").is_hidden()
    page.close()
    print("landing order, one-line headline, Play box and bottom line, step notes, panel lines, "
          "no dot-ring hero, real logos, every persona's card at four sizes, the Level tab and quiet tabs passed")


def check_round6(browser, file):
    """Each number card has one heading and no chip; the proof line has no rule bars; no scroll bar ever
    shows on the story, sealed, opening or open; no tab cuts or overlaps its words and
    every tab is reachable, with no Details label; How sharing works is a card
    with numbered steps; Story 9:16 swaps shape in place in the share pop-up without
    moving anything; and the landing has one Play block."""
    import re
    probe = """() => {
        const bars=[];
        for(const el of [document.documentElement,document.body,...document.querySelectorAll('.story, .story *')]){
            if(el!==document.documentElement&&el!==document.body&&!el.getClientRects().length)continue;
            const cs=getComputedStyle(el);
            const scroller=['auto','scroll'].includes(cs.overflowY)||['auto','scroll'].includes(cs.overflowX)||el===document.documentElement;
            const gutter=el.offsetWidth-el.clientWidth-parseFloat(cs.borderLeftWidth)-parseFloat(cs.borderRightWidth);
            const overflows=el.scrollHeight>el.clientHeight+1||el.scrollWidth>el.clientWidth+1;
            if(scroller&&overflows&&(gutter>0.5||cs.scrollbarWidth!=='none'))bars.push((el.id||el.className||el.tagName)+' '+el.scrollHeight+'/'+el.clientHeight);
        }
        return bars;}"""
    for width, height in ((1440, 900), (1512, 982), (1280, 800), (800, 600), (390, 844), (320, 568)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri() + "#story")
        wait_ready(page)
        assert page.locator("#story .story-eyebrow").count() == 0, "no small chips on the story cards"
        # No scroll bar, sampled while sealed, through the whole opening and once open.
        seen = set()
        for _ in range(12):
            seen.update(page.evaluate(probe))
            page.wait_for_timeout(50)
        page.locator("#story-next").click()
        for _ in range(90):
            seen.update(page.evaluate(probe))
            if page.evaluate("window.rewindStory().state") == "open" and _ > 70:
                break
            page.wait_for_timeout(50)
        assert page.evaluate("window.rewindStory().state") == "open"
        assert not seen, (width, "a scroll bar shows on the story", sorted(seen))
        for card in ("access",):
            # The Lilac word on top, the number under it, in reading order too; one heading.
            order = page.evaluate("""card => {const f=document.querySelector('.pcard-'+card+' .pcard-face');
                const k=f.querySelector('.pcard-kicker'),n=f.querySelector('.pcard-number');
                return {first:f.firstElementChild.className,k:k.getBoundingClientRect().bottom,n:n.getBoundingClientRect().top,
                  kickers:f.querySelectorAll('.pcard-kicker').length,color:getComputedStyle(k).color};}""", card)
            assert order["kickers"] == 1, (width, card, "one heading, not two")
        assert "Your agents reached" not in page.locator(".pcard-access").inner_text()
        bars = page.evaluate("""() => [...document.querySelectorAll('.pcard-proof, .pcard-proof *')].filter(el=>el.getClientRects().length).flatMap(el=>{
            const out=[];for(const pseudo of [null,'::before','::after']){const cs=getComputedStyle(el,pseudo);
              if(parseFloat(cs.borderLeftWidth)>0||parseFloat(cs.borderRightWidth)>0)out.push((el.className||el.tagName)+(pseudo||'')+' border');
              if(pseudo&&cs.content!=='none'&&cs.content!=='normal'&&!/counter/.test(cs.content)&&parseFloat(cs.width)<=6&&parseFloat(cs.height)>12)out.push(el.className+pseudo+' bar');}
            return out;})""")
        assert not bars, (width, "rule bars on the proof line", bars)
        assert "Your agent personality" not in page.locator(".pcard-persona").inner_text()
        page.locator("#story-next").click()
        page.wait_for_timeout(1200)
        assert not page.evaluate("window.rewindStory().open")
        # The pack's Share My Card opens the share pop-up; close it to read the page.
        assert page.locator("#share-dialog").evaluate("d=>d.open"), "Share My Card opens the share pop-up"
        close_share(page)
        # The tabs: one width, the number over the label over the note on one
        # left edge, nothing cut, and no Details label above them.
        assert page.locator("#details-title, .details-title").count() == 0
        assert page.locator("#finale-tabs").evaluate("el=>[...el.children].every(c=>c.getAttribute('role')==='tab')"), "only tabs in the tab list"
        tabs = page.evaluate("""() => [...document.querySelectorAll('#finale-tabs [role=tab]')].filter(t=>t.getClientRects().length).map(t=>{
            const b=e=>e.getBoundingClientRect(),r=b(t),n=b(t.querySelector('strong')),l=b(t.querySelector('.tab-label')),d=b(t.querySelector('.detail-note'));
            return {id:t.id,y:Math.round(r.y),w:r.width,h:r.height,nl:n.left,ll:l.left,lr:l.right,dl:d.left,nb:n.bottom,lt:l.top,lb:l.bottom,dt:d.top,
              fits:t.scrollHeight<=t.clientHeight+1&&t.scrollWidth<=t.clientWidth+1&&[...t.children].every(c=>{
                const cs=getComputedStyle(t),b=c.getBoundingClientRect();
                return c.scrollWidth<=c.clientWidth+1&&b.left>=r.left+parseFloat(cs.paddingLeft)-1&&b.right<=r.right-parseFloat(cs.paddingRight)+1;})};})""")
        assert len(tabs) == 4, tabs
        for tab in tabs:
            assert tab["fits"], (width, tab["id"], "the tab cuts its words")
            # In the side rail the number sits right of the label; in the phone row, above it.
            number_clear = tab["nb"] <= tab["lt"] + 1 or tab["nl"] >= tab["lr"]
            assert number_clear and tab["lb"] <= tab["dt"] + 1, (width, tab, "number, label and note overlap")
        # Every tab can be reached on screen; the page itself never scrolls sideways.
        for tab in TABS:
            # The tab row scrolls on its own on phones; a half-visible tab still needs scrolling.
            page.locator("#" + tab).evaluate("el=>el.scrollIntoView({block:'nearest',inline:'nearest'})")
            page.wait_for_timeout(250)
            box = page.locator("#" + tab).bounding_box()
            assert box["x"] >= -.5 and box["x"] + box["width"] <= width + .5, (width, tab, box)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        # The share pop-up: Story 9:16 swaps shape in place; nothing else moves.
        open_share(page)
        def layout():
            return page.evaluate("""() => {const r=s=>{const b=document.querySelector(s).getBoundingClientRect();return {x:b.x,y:b.y,w:b.width,h:b.height};};
                const toggle=document.querySelector('.format-toggle').getBoundingClientRect();
                const hit=document.elementFromPoint(toggle.x+toggle.width/2,toggle.y+toggle.height/2);
                return {card:r('#share-card'),dialog:r('#share-dialog'),format:r('.format-toggle'),share:r('.share-top-row'),
                  save:r('.share-block .recap-actions'),how:r('#share-how'),
                  toggleFree:!!hit&&!!hit.closest('.format-toggle'),cls:document.getElementById('share-card').className};}""")
        page.locator("#share-dialog").evaluate("d=>d.scrollTop=0")
        base = layout()
        for shape in ("story", "portrait", "story", "portrait"):
            page.locator(f"#format-{shape}").click(timeout=3000)
            page.wait_for_timeout(150)
            now = layout()
            assert "story" not in now["cls"].split(), (width, "the canvas never takes the overlay's class")
            assert now["toggleFree"], (width, shape, "the card covers the format toggle")
            for key in ("dialog", "share", "save", "how"):
                for k in ("x", "y", "w", "h"):
                    assert abs(now[key][k] - base[key][k]) <= 1, (width, shape, key, base[key], now[key])
            assert abs(now["format"]["y"] - base["format"]["y"]) <= 1, (width, shape, base["format"], now["format"])
            card, box = now["card"], now["dialog"]
            assert abs(card["h"] - base["card"]["h"]) <= 1 and abs(card["y"] - base["card"]["y"]) <= 1, (width, shape, card, base["card"])
            ratio = card["w"] / card["h"]
            assert abs(ratio - (0.5625 if shape == "story" else 0.8)) < .01, (width, shape, ratio)
            assert card["x"] >= box["x"] - .5 and card["x"] + card["w"] <= box["x"] + box["w"] + .5, (width, shape, card, box)
            assert card["x"] >= 0 and card["x"] + card["w"] <= width + .5, (width, shape, card)
            # The card never sits on the controls, and on desktops it is whole on screen.
            for key in ("format", "share", "save", "how"):
                other = now[key]
                assert not boxes_meet({"x": card["x"], "y": card["y"], "width": card["w"] - 1, "height": card["h"] - 1},
                                      {"x": other["x"], "y": other["y"], "width": other["w"] - 1, "height": other["h"] - 1}), (width, shape, key)
            if width > 900:
                assert card["y"] + card["h"] <= height + .5, (width, shape, "card fits the viewport", card)
        # How sharing works: a card with the check line, three numbered steps and Post with.
        how = page.locator("#share-how")
        assert page.locator("#share-check").is_visible()
        # The card shows counts only, so the check line says exactly that.
        assert page.locator("#share-check").inner_text().strip() == "Check the card before you post. It shows counts only.", \
            page.locator("#share-check").inner_text()
        page.locator("#share-how summary").click()
        assert page.locator(".share-steps > li").count() == 3
        assert page.locator(".share-steps #post-with").is_visible()
        # Step 2 follows Post with: Text only changes what it says, Card brings it back.
        step = page.locator("#share-step-2").inner_text()
        page.locator('#post-with [data-post="text"]').click()
        assert page.locator("#share-step-2").inner_text() != step
        page.locator('#post-with [data-post="card"]').click()
        assert page.locator("#share-step-2").inner_text() == step
        box = how.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, box)
        assert_no_banned(visible_text(page), f"card page {width}x{height}")
        close_share(page)
        assert not errors, errors
        page.close()
    # The landing: one Play block. The round 5b Play button (disc and drawn ring), alone
    # in its box; the dates and length and the privacy line sit at the bottom.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri())
    wait_ready(page)
    assert page.locator("#start .start-disc .start-ring .ring-draw").count() == 1, "round 5b Play button"
    assert page.locator("#start").inner_text().strip() == "Play My Rewind"
    meta = page.locator("#intro-range").inner_text()
    assert re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}(, \d{4})? to [A-Z][a-z]{2} \d{1,2}, \d{4} · About \d+ minutes?( · Example history)?", meta), meta
    assert page.locator("#intro-note").count() == 0, "no two-line note under Play"
    assert "Replay your coding agents" not in page.locator("#intro").inner_text()
    assert_landing_foot(page, 1440, 900)
    page.close()
    print("chip-free number cards with the word on top, a proof line without bars, no story scroll bar, "
          "aligned tabs without a label, the sharing card, a steady Story 9:16 switch and the Play block passed")



def check_round6_review(browser, file):
    """The replay's systems pill is Lilac and
    never dims; canvas access tags never scale below full size; the dates line never
    starts a line with a dot; no hidden dock control takes focus before Play; the pack
    works by keyboard alone and its number cards read the settled number; the closed
    sharing line follows Post with; and landscape phones keep the steps and the
    counters clear of the timeline."""
    LILAC = "rgb(210, 142, 255)"
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(file.as_uri())
    wait_ready(page)
    # Nothing in the dock is a tab stop on the landing.
    stops = page.evaluate("""() => { const out=[];
        for(const el of document.querySelectorAll('#timeline,#play,#restart,#speed'))out.push(getComputedStyle(el).visibility);
        return out; }""")
    assert all(v == "hidden" for v in stops), stops
    page.locator("#start").click()
    page.wait_for_timeout(600)
    assert page.locator("#systems").evaluate("el=>getComputedStyle(el).backgroundColor") == LILAC
    # Bands dim the words, never the pill.
    page.evaluate("document.body.classList.add('band-open')")
    assert page.locator("#systems-count").evaluate("el=>getComputedStyle(el).opacity") == "1"
    page.evaluate("document.body.classList.remove('band-open')")
    page.close()
    # The dates line on phones: dates on line 1, the rest on line 2, no leading dot.
    for width, height in ((390, 844), (320, 568)):
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(file.as_uri())
        wait_ready(page)
        lines = page.evaluate("""() => { const rows=new Map();
            for(const el of document.querySelectorAll('#intro-range > span')){
              if(!el.getClientRects().length)continue;
              const r=el.getBoundingClientRect(),key=Math.round(r.top);
              if(!rows.has(key))rows.set(key,[]);rows.get(key).push(el.textContent.trim());}
            return [...rows.values()]; }""")
        assert lines and all(row[0] != "\u00b7" for row in lines), (width, lines)
        # Small phones: the landing scrolls as one, so every step caption is reachable.
        caps = page.evaluate("""() => [...document.querySelectorAll('.step-caption')].map(c=>{
            const r=c.getBoundingClientRect(),p=document.querySelector('#start').getBoundingClientRect();
            return r.bottom<=p.top+1||r.top>=p.bottom-1;})""")
        assert all(caps), (width, "a step caption sits under Play", caps)
        page.close()
    # Landscape phones: the steps keep their captions above Play; the counters stay
    # above the date pill; the scene is taller than a strip.
    for width, height in ((844, 390), (667, 375)):
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(file.as_uri())
        wait_ready(page)
        play = page.locator("#start").bounding_box()
        for cap in page.locator(".step-caption").all():
            box = cap.bounding_box()
            assert box and box["y"] + box["height"] <= play["y"] + 1, (width, box, play)
        page.locator("#start").click()
        page.wait_for_timeout(800)
        aside = page.locator("aside").bounding_box()
        label = page.locator("#timeline-label").bounding_box()
        assert aside["y"] + aside["height"] <= label["y"], (width, aside, label)
        assert not errors, errors
        page.close()
    # The story by keyboard alone (phone): Space opens the pack, Right shows every card
    # at once, each card reads the settled number, and Escape closes the story.
    import json, re
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(file.as_uri() + "#story")
    wait_ready(page)
    page.wait_for_timeout(200)
    assert page.evaluate("document.activeElement.id") == "pack-heading"
    page.keyboard.press("Space")
    assert page.evaluate("window.rewindStory().state") == "opening"
    page.keyboard.press("ArrowRight")
    state = page.evaluate("window.rewindStory()")
    assert state["state"] == "open" and state["flipped"] == len(state["cards"]), state
    labels = [c["label"] for c in pack_cards(page)]
    assert len(labels) == 3, labels
    assert plural(data["identities"]["systemCount"], "system", "systems") in labels[2], labels
    assert not any("identit" in l.lower() for l in labels), labels
    assert labels[2] in page.locator("#story-live").text_content()
    page.wait_for_timeout(100)
    assert page.evaluate("document.activeElement.id") == "story-next"
    page.keyboard.press("Escape")
    assert not page.evaluate("window.rewindStory().open")
    page.close()
    # The card page: the closed sharing line follows Post with.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    open_share(page)
    page.locator("#share-how summary").click()
    page.locator('#post-with [data-post="text"]').click()
    line = page.locator("#share-check").inner_text()
    page.locator('#post-with [data-post="card"]').click()
    assert page.locator("#share-check").inner_text() not in ("", line), "the check line follows Post with"
    # The share card is clean. Each format draws only the persona name, its
    # tagline, the three stats (true totals from the data) and the privacy line: no chips, no
    # systems, no level, no proof line and no edition pill. The saved PNG is the preview.
    check_clean_share_card(page, data)
    # One footnote since the invite button went: the video browser note.
    assert page.locator(".share-foot").count() == 1 and page.locator("#cyera-only").count() == 0
    assert page.evaluate("document.activeElement.id") != "recap"
    assert not errors, errors
    page.close()
    print("Lilac replay pill, steady dates line, quiet dock, landscape layouts, "
          "the pack by keyboard, settled-number labels and the sharing line passed")


def check_clean_share_card(page, data):
    import re
    agents = sum(1 for x in data["sessions"] if x.get("role") != "subagent")
    subs = sum(1 for x in data["sessions"] if x.get("role") == "subagent")
    tokens = sum((e.get("input") or 0) + (e.get("output") or 0) + (e.get("cacheRead") or 0) + (e.get("cacheWrite") or 0)
                 for x in data["sessions"] for e in x["events"])
    expect_tokens = page.evaluate("n=>new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:1}).format(Math.round(n))", tokens)
    persona = page.locator("#endcard-name").text_content().strip()
    # Only the last whole draw counts: the card starts each draw by filling its full area.
    page.evaluate("""() => {window.__card=[];const P=CanvasRenderingContext2D.prototype,ft=P.fillText,fr=P.fillRect;
        P.fillRect=function(x,y,w,h){if(this.canvas.id==='share-card'&&!x&&!y&&w===this.canvas.width&&h===this.canvas.height){window.__card=[];window.__cardDraws=(window.__cardDraws||0)+1;}return fr.apply(this,arguments);};
        P.fillText=function(t,...a){if(this.canvas.id==='share-card')window.__card.push(String(t));return ft.call(this,t,...a);};}""")
    for fmt, height in (("story", 1920), ("portrait", 1350)):
        page.evaluate("window.__card=[]")
        page.locator(f"#format-{fmt}").click()
        # Wait for the opening flip and count-up to finish: no new draw for 600 ms.
        page.wait_for_timeout(300)
        for _ in range(40):
            n = page.evaluate("window.__cardDraws")
            page.wait_for_timeout(600)
            if page.evaluate("window.__cardDraws") == n:
                break
        assert page.locator("#share-card").evaluate("c=>c.height") == height, fmt
        face = page.evaluate("window.__card")
        # The finished face: the product name beside the logo, then the persona name, the
        # tagline, the stats and the footer.
        assert face and face[0] == "Agent Rewind" and face[1] == persona, (fmt, face[:3])
        assert expect_tokens in face and f"{agents:,}" in face and f"{subs:,}" in face, (fmt, face, expect_tokens, agents, subs)
        for label in ("AI tokens", "Agents started", "Sub-agents started", "Runs on my computer. Nothing is uploaded."):
            assert label in face, (fmt, label, face)
        banned = ("My level", "Agent Rewind 20", "What my agents accessed", "Agents and sub-agents", "used by ", "Top model", "reached in", "identit")
        assert not [t for t in face if any(b in t.lower() for b in map(str.lower, banned))], (fmt, face)
        assert not [t for t in face if re.fullmatch(r"[\d,]+ systems?", t)], (fmt, face)
        assert len(face) <= 1 + 3 + 6 + 2, (fmt, "only the product name, name, tagline, three stats and the footer", face)
        stats = [t for t in face if t in (expect_tokens, f"{agents:,}", f"{subs:,}")]
        assert stats[:3] == [expect_tokens, f"{agents:,}", f"{subs:,}"], (fmt, stats)


def check_v14(browser, file):
    """The dark step cards answer hover with
    a Lilac glow that follows the pointer and a slight tilt, keyboard focus with the same glow
    and a Deep Purple ring but no tilt, reduced motion with the glow alone; the access map's
    branch lines are Stone at 63% (#A4A39D on Natural) and its moving Lilac segments are 3 px
    with round caps; a replay band's hover lines are grey Stone and never pause the replay."""
    def glow(loc):
        return loc.evaluate("""e => {const c=getComputedStyle(e);return {t:c.transform,glow:getComputedStyle(e,'::after').opacity,
            sheen:getComputedStyle(e,'::before').transform,border:c.borderTopColor,outline:c.outlineStyle+' '+c.outlineColor}}""")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(file.as_uri())
    wait_ready(page)
    step = page.locator(".intro-process .step").nth(1)
    assert glow(step)["glow"] == "0", glow(step)
    box = step.bounding_box()
    page.mouse.move(5, 5)
    page.mouse.move(box["x"] + box["width"] * .75, box["y"] + box["height"] * .3, steps=6)
    page.wait_for_timeout(600)
    g = glow(step)
    assert g["glow"] == "1" and g["t"].startswith("matrix3d") and g["border"] == STONE_RGB, ("hover glow and tilt", g)
    assert g["sheen"] != "none", ("the sheen drifts with the pointer", g)
    page.mouse.move(5, 5)
    page.wait_for_timeout(600)
    assert glow(step)["glow"] == "0", glow(step)
    for _ in range(12):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.getAttribute('aria-controls')") == "step-pop-2":
            break
    assert page.evaluate("document.activeElement.getAttribute('aria-controls')") == "step-pop-2"
    page.wait_for_timeout(600)
    g = glow(step)
    assert g["glow"] == "1" and g["t"] == "matrix(1, 0, 0, 1, 0, -4)" and g["outline"] == "solid " + DEEP_PURPLE_RGB, ("focus glow, no tilt", g)
    assert not errors, errors
    page.close()
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto(file.as_uri())
    wait_ready(page)
    step = page.locator(".intro-process .step").nth(2)
    box = step.bounding_box()
    page.mouse.move(5, 5)
    page.mouse.move(box["x"] + box["width"] * .8, box["y"] + box["height"] * .2, steps=6)
    page.wait_for_timeout(200)
    g = glow(step)
    assert g["glow"] == "1" and g["t"] == "none" and g["sheen"] == "none", ("reduced motion: glow only", g)
    page.close()
    # The map: record every stroke on the map canvas.
    natural, stone, target = (238, 237, 231), (120, 119, 113), (164, 163, 157)
    assert all(abs(n + (s_ - n) * .63 - t) <= 1.5 for n, s_, t in zip(natural, stone, target))
    context, page, errors = map_page(browser, file, 1440, 900)
    m = page.evaluate("window.rewindMap()")
    record = """() => {window.__st=[];const P=CanvasRenderingContext2D.prototype,st=P.stroke;
        P.stroke=function(...a){if(this.canvas.id==='map-canvas')window.__st.push({c:typeof this.strokeStyle==='string'?this.strokeStyle:'gradient',
          a:+this.globalAlpha.toFixed(3),w:this.lineWidth,cap:this.lineCap,dash:this.getLineDash().length});return st.apply(this,a);};}"""
    page.clock.run_for(int(m["duration"] * 450))
    page.evaluate(record)
    page.clock.run_for(50)
    strokes = page.evaluate("window.__st")
    grey = [x for x in strokes if x["c"] == "#787771"]
    assert grey and all(x["a"] == .63 and x["w"] == 1 for x in grey), ("branch lines", grey[:3])
    tips = [x for x in strokes if x["c"] == "gradient"]
    assert tips and all(x["w"] == 3 and x["cap"] == "round" for x in tips), ("growing tips", tips[:3])
    page.clock.run_for(int((m["duration"] + .5) * 1000))
    pulses = []
    for _ in range(80):
        page.evaluate(record)
        page.clock.run_for(50)
        pulses = [x for x in page.evaluate("window.__st") if x["c"] == "#d28eff"]
        if pulses:
            break
    assert pulses and all(x["w"] == 3 and x["cap"] == "round" for x in pulses), ("idle pulses", pulses[:3])
    assert not errors, errors
    context.close()
    # On the chandelier map (desktop and short landscape) a name wraps to two lines at
    # most and is never cut ("Other Claude connectors" at 844 x 390).
    for width, height in ((1440, 900), (844, 390)):
        context, page, errors = map_page(browser, file, width, height)
        page.clock.run_for(int((page.evaluate("window.rewindMap()")["duration"] + .5) * 1000))
        for st in page.evaluate("window.rewindMap().stations"):
            if st["kind"] == "more" or not st.get("lines"):
                continue
            assert len(st["lines"]) <= 2 and " ".join(st["lines"]) == st["full"], (width, st["full"], st["lines"])
        assert not errors, errors
        context.close()
    # A replay band: hovering it, Skip and its link draws grey Stone lines only, and the
    # replay keeps playing.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(file.as_uri())
    wait_ready(page)
    page.mouse.move(5, 5)
    page.locator("#start").click()
    page.wait_for_timeout(300)
    beat = next(b for b in page.evaluate("window.rewindPacing().milestones") if b.get("kind") == "message")
    seek(page, beat["position"] - .4)
    for _ in range(80):
        if page.evaluate("window.rewindPlayback().milestoneActive"):
            break
        page.wait_for_timeout(100)
    page.wait_for_timeout(500)
    card = page.locator("#milestone-card")
    card.hover(position={"x": 40, "y": 20})
    page.wait_for_timeout(300)
    look = card.evaluate("e=>{const c=getComputedStyle(e);return [c.outlineStyle,c.outlineWidth,c.outlineColor,c.boxShadow]}")
    assert look == ["solid", "1px", STONE_RGB, "none"], ("band hover line", look)
    assert page.evaluate("window.rewindPlayback().playing"), "hover never pauses the replay"
    page.locator("#milestone-skip").hover()
    page.wait_for_timeout(300)
    skip = page.locator("#milestone-skip").evaluate("e=>{const c=getComputedStyle(e);return [c.borderTopColor,c.outlineStyle,c.boxShadow]}")
    assert skip == [STONE_RGB, "none", "none"], ("Skip hover", skip)
    link = page.locator("#milestone-context a")
    link.hover()
    page.wait_for_timeout(200)
    assert link.evaluate("e=>[getComputedStyle(e).outlineStyle,getComputedStyle(e).boxShadow]") == ["none", "none"]
    assert page.evaluate("window.rewindPlayback().playing"), "hover never pauses the replay"
    assert not errors, errors
    page.close()
    # No "week" in About or Assets (the Orbiter rule says 28 days).
    import re
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri())
    wait_ready(page)
    for button, dialog in (("#about-button", "#about"), ("#assets-button", "#assets")):
        page.locator(button).click()
        page.wait_for_timeout(300)
        text = page.locator(dialog).inner_text()
        assert text.strip() and not re.search(r"\bweeks?\b", text, re.I), (dialog, "week")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
    assert "Active on half or more of the days, over 28 days or more." in page.locator("#assets").text_content()
    assert not re.search(r"\bweeks?\b", page.evaluate(PAGE_TEXT), re.I), "week on the page"
    page.close()
    print("dark step cards (glow, tilt, focus, reduced motion), map lines, band hovers and no week passed")


def check_unnamed_connectors(browser, file):
    """Connectors Rewind cannot name are one
    "Other Claude connectors" system (used by N) in the replay's access lists and the
    card page's Access panel, and one item in the hover cards' Logins row. Named
    connectors keep their own rows and product marks, and the identity data behind
    the logins keeps its true total."""
    import json, re
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    ids = data["identities"]
    unnamed = ids["unnamedConnectors"]
    assert unnamed["count"] >= 2, "the demo shows more than one unnamed connector"
    assert any(x["kind"] == "connector" and x.get("named") for x in ids["list"]), "the demo shows named connectors"
    assert ids["systems"]["Other connectors"]["agents"] == unnamed["usedBy"], (ids["systems"]["Other connectors"], unnamed)
    title = "Other Claude connectors"

    def check_group(rows, name_sel, count_sel, where):
        """Exactly one row for all unnamed connectors, with the export's used-by count."""
        found = rows.evaluate_all("""(rows,[n,c]) => rows.map(r=>[r.querySelector(n).textContent,r.querySelector(c).textContent,r.innerText])""",
                                  [name_sel, count_sel])
        group = [f for f in found if f[0] == title]
        assert len(group) == 1, (where, found)
        assert int(group[0][1].replace(",", "")) == unnamed["usedBy"], (where, group)
        texts = [f[2] for f in found]
        assert sum(t.count("Other Claude connector") for t in texts) == 1, (where, "listed once", [t.replace("\n", " | ") for t in texts])
        assert not any(re.search(r"\bConnector \d", t) for t in texts), where
        return group[0]

    named = [x["name"].removesuffix(" connector") for x in ids["list"] if x["kind"] == "connector" and x.get("named")]
    for width, height in ((1440, 900), (1280, 800), (800, 600), (390, 844)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(file.as_uri())
        wait_ready(page)
        snap = page.evaluate("window.rewindSnapshot()")
        final = snap["finalIdentityRows"]
        assert snap["totalIdentities"] == ids["count"] == len(snap["identityList"]), snap["totalIdentities"]
        assert sum(r["logins"] for r in final) == ids["count"], final
        group = [r for r in final if r["group"]]
        assert len(group) == 1 and group[0]["logins"] == unnamed["count"] and group[0]["agents"] == unnamed["usedBy"], group
        assert group[0]["name"] == title
        # The replay's full access list (opened by See All) near the end.
        page.locator("#start").click()
        seek(page, page.evaluate("window.rewindPlayback().recapAt") - .5)
        if page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        page.wait_for_timeout(100)
        snap = page.evaluate("window.rewindSnapshot()")
        assert snap["displayedSystems"] == snap["totalSystems"] == ids["systemCount"], snap["displayedSystems"]
        # See All opens the full list, in the panel on desktop, as a panel on phones.
        if page.locator("#access-more").is_visible():
            page.locator("#access-more").click()
        page.wait_for_timeout(50)
        listed = "#access-pop" if width <= 720 else "#access-bars"
        check_group(page.locator(f"{listed} .access-pill"), ".access-name", ".access-count", f"replay {width}")
        pop = page.locator(listed).bounding_box()
        assert pop["x"] >= 0 and pop["x"] + pop["width"] <= width + .5, (width, pop)
        # Named connectors keep their product mark: a filled logo, not the plug icon.
        marks = page.evaluate("""([names,listed]) => names.map(n => {
            const row=[...document.querySelectorAll(listed+' .access-pill')].find(r=>r.querySelector('.access-name').textContent===n);
            return row ? row.querySelector('svg path')?.getAttribute('fill') : 'missing';})""", [named, listed])
        assert all(m == "currentColor" for m in marks), (named, marks)
        page.keyboard.press("Escape")
        if width > 720 and page.locator("#access-more").get_attribute("aria-expanded") == "true":
            page.locator("#access-more").click()
        page.screenshot(path=str(ROOT / f"out/browser-r4b-replay-{width}x{height}.png"))
        # Hover cards: unnamed connectors are one item, with their count when more than one.
        for s in data["sessions"]:
            words = page.evaluate("id => window.rewindIdentityWords(id)", s["id"])
            items = [w for w in words["words"] if w.startswith("Other Claude connector")]
            assert len(items) <= 1, words
            assert not any(re.search(r"\bConnector \d", w) for w in words["words"]), words
        # Agents fade out just before the summary, so hover a little earlier.
        seek(page, page.evaluate("window.rewindPlayback().recapAt") - 3)
        page.wait_for_timeout(300)
        # The Login(s) line of each agent's card (Top access may also say "Other Claude connectors").
        tips = page.evaluate("""() => [...document.querySelectorAll('.agent-hit:not(.system-hit)')].map(b => {
            b.focus(); const dts=[...document.querySelectorAll('#agent-tip dt')].map(d=>d.textContent);
            const dt=[...document.querySelectorAll('#agent-tip dt')].find(d=>/^Logins?$/.test(d.textContent));
            const text=dt?dt.nextElementSibling.innerText:''; b.blur(); return {text,dts};})""")
        assert tips and not any(re.match(r"Identit", d) for t in tips for d in t["dts"]), "the hover row says Login(s)"
        texts = [t["text"] for t in tips]
        assert not any(t.count("Other Claude connector") > 1 for t in texts), texts
        assert any("Other Claude connector" in t for t in texts), "a hover card names the group"
        assert not any(re.search(r"\bConnector \d", t) for t in texts)
        # Login, one; Logins, more than one.
        for t in tips:
            dt = next((d for d in t["dts"] if re.fullmatch(r"Logins?", d)), None)
            if dt:
                many = "," in t["text"] or re.search(r"\(\d+\)|\+\d+", t["text"])
                assert (dt == "Logins") == bool(many), t
        # The card page's Access panel.
        seek(page, page.evaluate("window.rewindPlayback().duration"))
        page.wait_for_timeout(300)
        page.locator("#recap-access-title").click()
        page.wait_for_timeout(50)
        assert page.locator("#recap-systems-count").inner_text() == str(ids["systemCount"])
        check_group(page.locator("#recap-access-bars .recap-row"), ".recap-row-name > span", "strong", f"summary {width}")
        row = page.locator("#recap-access-bars .recap-row", has_text=title)
        row.scroll_into_view_if_needed()
        box = row.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + .5, (width, box)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (width, "page overflows sideways")
        page.screenshot(path=str(ROOT / f"out/browser-r4b-summary-{width}x{height}.png"))
        assert not errors, errors
        page.close()
    # About and Assets explain the group and never number connectors.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#about-button").click()
    page.evaluate("document.querySelectorAll('#about details').forEach(d=>d.open=true)")
    about = page.locator("#about").inner_text()
    # The About says all unnamed connectors count as one system.
    assert "All unnamed connectors count as one system" in about, about
    assert not re.search(r"\bConnector \d", about)
    page.locator("#close-about").click()
    page.locator("#assets-button").click()
    assets = page.locator("#assets").inner_text()
    assert "Other Claude connectors" in assets and "Rewind cannot read their names" in assets
    assert "Rewind cannot tell which product they are" in assets
    assert not re.search(r"\bConnector \d", assets)
    page.close()
    print("one Other Claude connectors system in the replay list, the Access panel, hover Login(s) rows, "
          "About and Assets; no numbered connectors passed")


def check_skip_band(browser, file):
    """Every band, the opening one included, has a small Skip. A click,
    Enter, Space or Escape ends the band within ~400 ms; the replay keeps playing and its
    position never runs ahead of normal playback. Escape does nothing to the band while
    About is open. Focus goes to Play after a keyboard skip, nowhere after a mouse click.
    Hit area >= 40 px (44 on phones), clear of the title. Hidden in the video export."""
    snap = lambda page: page.evaluate("({...window.rewindPlayback(), focus: document.activeElement.id})")

    def band(page, beat):
        # Pause first, seek just before the beat, then play into it.
        if page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        seek(page, beat["position"] - .05)
        page.locator("#play").click()
        page.clock.run_for(600)  # past its 0.3 s entrance
        assert page.evaluate("window.rewindPlayback().milestoneActive"), beat

    def skipped(page, before, how):
        # Closed within ~400 ms, still playing, and no further than playback at its speed.
        page.clock.run_for(400)
        after = snap(page)
        assert not after["milestoneActive"] and page.locator("#milestone").is_hidden(), (how, after)
        assert after["playing"], (how, "Skip never pauses the replay")
        assert after["position"] - before["position"] <= .4 + .02, (how, "no jump forward at speed 1", before, after)
        page.clock.run_for(500)
        assert snap(page)["position"] > after["position"], (how, "the replay advances after a skip")
        return after

    export_css = re.search(r"exportStyle\.textContent = `(.*?)`;", (ROOT / "web/video.js").read_text(), re.S).group(1)
    for width, height, reduced in ((1440, 900, False), (390, 844, False), (1440, 900, True)):
        where = (width, height, reduced)
        page = browser.new_page(viewport={"width": width, "height": height},
                                reduced_motion="reduce" if reduced else "no-preference")
        page.clock.install()
        page.goto(file.as_uri())
        page.locator("#start").click()
        page.mouse.move(0, 0)
        page.clock.run_for(800)
        skip = page.locator("#milestone-skip")
        # The opening band: Skip shows, hovering it never holds, a click ends the band.
        assert page.locator("#milestone.cinematic").is_visible() and skip.is_visible(), where
        assert skip.get_attribute("aria-label") == "Skip this moment" and skip.inner_text().strip() == "Skip"
        skip.hover()
        assert not page.evaluate("window.rewindPlayback().milestoneHeld"), (where, "the opening band never holds")
        before = snap(page)
        skip.click()
        if reduced:
            page.clock.run_for(20)
            assert not page.evaluate("window.rewindPlayback().milestoneActive"), (where, "reduced motion skips at once")
        after = skipped(page, before, (where, "opening click"))
        assert after["focus"] not in ("play", "milestone-skip"), (where, "a mouse skip moves no focus", after["focus"])
        page.mouse.move(0, 0)
        beats = sorted(page.evaluate("window.rewindPacing().milestones"), key=lambda m: m["position"])[1:]  # [0] is the opening
        assert len(beats) >= 3, beats
        # A normal band: in place, clear of the title, 40 px hit area (44 px on phones).
        band(page, beats[0])
        assert not page.locator("#milestone.cinematic").count() and skip.is_visible(), where
        b, card = skip.bounding_box(), page.locator("#milestone-card").bounding_box()
        title = page.locator("#milestone-title").bounding_box()
        assert round(b["height"]) == 28, b
        assert card["x"] <= b["x"] and b["x"] + b["width"] <= card["x"] + card["width"] + .5 and b["y"] - card["y"] < 20, (where, b, card)
        assert b["y"] + b["height"] <= title["y"] or b["x"] >= title["x"] + title["width"], (where, "Skip covers the title", b, title)
        day = page.locator("#milestone-date").bounding_box()
        assert day["x"] + day["width"] + 4 <= b["x"], (where, "Skip covers the date row", b, day)
        # Hovering holds the band's reading timer (unchanged); the hint sits left of Skip or hides.
        skip.hover()
        assert page.evaluate("window.rewindPlayback().milestoneHeld"), where
        page.mouse.move(0, 0)
        reach = 8 if width <= 720 else 6
        for dy in (-reach + 1, b["height"] + reach - 1):
            assert page.evaluate("([x,y])=>document.elementFromPoint(x,y)?.closest('#milestone-skip')!==null",
                                 [b["x"] + b["width"] / 2, b["y"] + dy]), (where, "hit area", dy)
        styles = skip.evaluate("el=>{const s=getComputedStyle(el);return [s.color,s.borderTopColor,s.fontSize,s.fontWeight]}")
        # Black text and a 1 px Black edge; 14 px Medium.
        assert styles == ["rgb(22, 9, 35)", "rgb(22, 9, 35)", "14px", "500"], styles
        # Hidden in the video export: the export's own hide list covers it.
        page.add_style_tag(content=export_css)
        assert skip.evaluate("el=>getComputedStyle(el).visibility") == "hidden", (where, "Skip shows in the video")
        page.evaluate("document.querySelectorAll('style').forEach(s=>{if(s.textContent.includes('cursor:none'))s.remove()})")
        assert skip.evaluate("el=>getComputedStyle(el).visibility") == "visible"
        # Keyboard: Enter on Skip ends the band and focus goes to Play.
        skip.focus()
        before = snap(page)
        page.keyboard.press("Enter")
        after = skipped(page, before, (where, "Enter"))
        assert after["focus"] == "play", (where, "focus goes to Play", after["focus"])
        # Space on Skip does the same and never toggles the replay.
        band(page, beats[1])
        skip.focus()
        before = snap(page)
        page.keyboard.press("Space")
        after = skipped(page, before, (where, "Space"))
        assert after["focus"] == "play", (where, after["focus"])
        # Escape skips when nothing else is open...
        band(page, beats[2])
        page.evaluate("document.activeElement.blur()")
        before = snap(page)
        page.keyboard.press("Escape")
        skipped(page, before, (where, "Escape"))
        # ...but not while About is open: Escape closes About and the band stays.
        band(page, beats[0])
        page.locator("#about-button").click()
        assert page.locator("#about").evaluate("d=>d.open")
        page.keyboard.press("Escape")
        assert not page.locator("#about").evaluate("d=>d.open")
        assert page.evaluate("window.rewindPlayback().milestoneActive"), (where, "Escape with About open must not skip")
        if page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        before = snap(page)
        page.clock.run_for(1000)
        assert page.evaluate("window.rewindPlayback().milestoneActive"), (where, "the band held while paused")
        # A skip while paused still closes the band, and the replay stays paused.
        skip.click()
        page.clock.run_for(400)
        after = snap(page)
        assert not after["milestoneActive"] and not after["playing"] and after["position"] == before["position"], (where, after)
        page.close()
    print("Skip on every band (opening included): click, Enter, Space and Escape end it within 400 ms, the replay "
          "keeps playing with no jump, Escape waits for About, focus, hit area, reduced motion, phone, hidden in video passed")


def check_play_pause(browser, file):
    """Play/Pause answers
    every press and its icon and label always say the real state.
    - A click held down (a normal slow click or a phone tap) toggles. The icon used to be
      rebuilt ~10 times a second while playing, so a press that began on the icon lost
      its click and Pause did nothing.
    - Space plays and pauses wherever focus sits in the replay (Speed, Restart, the
      timeline, an agent, the logo, Music, Play itself), exactly once, and never also
      presses the focused button. Holding Space toggles once. Space on a band's Skip still
      skips (check_skip_band). Not on the landing's controls, with About open, in the map or
      on the card page.
    - Pause freezes position, counters and a band's reading timer, in the opening band and
      a held band; a hidden tab never jumps on return; nothing covers Play at four sizes."""
    PAUSE_PATH = "M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"
    state = lambda page: page.evaluate("""() => {const b=document.getElementById('play'),pb=window.rewindPlayback(),sn=window.rewindSnapshot();
        return {...pb, label:b.getAttribute('aria-label'), path:b.querySelector('path')?.getAttribute('d'),
          tokens:sn.displayedTokens, animT:sn.animT, ringT:sn.ringT, speedText:document.getElementById('speed').textContent,
          about:document.getElementById('about').open, focus:document.activeElement.id||document.activeElement.className}}""")

    def synced(page, where):
        s = state(page)
        assert s["label"] == ("Pause replay" if s["playing"] else "Play replay"), (where, "label", s)
        assert (s["path"] == PAUSE_PATH) == s["playing"], (where, "icon", s)
        return s

    def frozen(page, where):
        a = synced(page, where)
        assert not a["playing"], (where, "paused", a)
        page.clock.run_for(1500)
        b = synced(page, where)
        for key in ("position", "milestoneElapsed", "tokens", "animT", "ringT"):
            assert a[key] == b[key], (where, "moves while paused", key, a[key], b[key])

    def at(page, position):
        if state(page)["playing"]:
            page.locator("#play").click()
        seek(page, position)

    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.clock.install()
    page.goto(file.as_uri())
    page.locator("#start").click()
    page.mouse.move(0, 0)
    page.clock.run_for(600)
    s = synced(page, "after Play My Rewind")
    assert s["playing"] and s["milestoneActive"], s
    # Space right after Play My Rewind (its button hides under focus) pauses, then plays.
    page.keyboard.press("Space")
    s = synced(page, "Space after start")
    assert not s["playing"], ("Space after Play My Rewind pauses", s)
    frozen(page, "paused in the opening band")
    page.keyboard.press("Space")
    assert synced(page, "Space again")["playing"]
    page.clock.run_for(6000)
    beats = sorted(page.evaluate("window.rewindPacing().milestones"), key=lambda m: m["position"])
    gaps = [(a["position"], b["position"]) for a, b in zip(beats, beats[1:]) if b["position"] - a["position"] > 3]
    calm = gaps[0][0] + 1  # a stretch with no band for at least 2 s of replay
    # A held click (down, 250 ms, up) on the icon toggles both ways, every time.
    for attempt in range(3):
        at(page, calm)
        page.locator("#play").click()
        assert synced(page, "playing before the held click")["playing"]
        page.clock.run_for(300)
        box = page.locator("#play").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.clock.run_for(250)
        page.mouse.up()
        s = synced(page, ("held click pauses", attempt))
        assert not s["playing"], ("a held click on Pause must pause", attempt, s)
        page.mouse.down()
        page.clock.run_for(250)
        page.mouse.up()
        assert synced(page, ("held click plays", attempt))["playing"], ("a held click on Play must play", attempt)
        page.mouse.move(0, 0)
    # Space toggles once wherever focus sits in the replay and never presses that control.
    at(page, calm)
    page.locator("#play").click()
    page.clock.run_for(300)
    hits = page.locator(".agent-hit")
    assert hits.count(), "an agent to focus"
    targets = ["#speed", "#restart", "#timeline", ".agent-hit", ".brand", "#music", "#play", "#about-button"]
    for target in targets:
        page.locator(target).first.focus()
        before = synced(page, target)
        page.keyboard.press("Space")
        page.clock.run_for(50)
        after = synced(page, target)
        assert after["playing"] != before["playing"], (target, "Space toggles play/pause", before, after)
        assert after["speedText"] == before["speedText"], (target, "Space must not change the speed")
        assert after["position"] >= before["position"] - .01, (target, "Space must not restart", before, after)
        assert not after["about"], (target, "Space must not open About")
        assert after["focus"] == before["focus"], (target, "focus stays", after["focus"])
    # Holding Space (key repeat) toggles once.
    page.evaluate("document.activeElement.blur()")
    before = synced(page, "hold Space")["playing"]
    page.keyboard.down("Space")
    for _ in range(4):
        page.keyboard.down("Space")
    page.keyboard.up("Space")
    assert synced(page, "held Space")["playing"] != before, "holding Space toggles exactly once"
    # A held band: pause freezes its reading timer and the counters; Play resumes it.
    held = next(b for b in beats if b["kind"] != "opening" and b["position"] > calm)
    at(page, held["position"] - .05)
    page.locator("#play").click()
    page.clock.run_for(800)
    assert page.evaluate("window.rewindPlayback().milestoneActive"), held
    page.locator("#play").click()
    frozen(page, "paused in a held band")
    page.locator("#play").click()
    page.clock.run_for(300)
    s = synced(page, "resumed band")
    assert s["playing"] and s["milestoneElapsed"] > 0
    # After a Skip, a seek and a speed change, Play still toggles and the icon follows.
    page.locator("#milestone-skip").click()
    page.clock.run_for(400)
    for step in ("skip", "seek", "speed"):
        if step == "seek":
            seek(page, calm)
        if step == "speed":
            page.locator("#speed").click()
        before = synced(page, step)["playing"]
        page.locator("#play").click()
        assert synced(page, step)["playing"] != before, (step, "Play toggles")
    # Space does nothing with About open; Escape closes About first.
    page.locator("#about-button").click()
    before = synced(page, "About")["playing"]
    page.keyboard.press("Space")
    assert synced(page, "About")["playing"] == before, "Space must not toggle behind About"
    page.keyboard.press("Escape")
    # A hidden tab never moves the replay, and it picks up where it was.
    if not state(page)["playing"]:
        page.locator("#play").click()
    seek(page, calm)
    hide = "h=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>h});document.dispatchEvent(new Event('visibilitychange'))}"
    page.evaluate(hide, True)
    a = state(page)
    page.clock.run_for(2000)
    assert state(page)["position"] == a["position"], "a hidden tab holds the replay"
    page.evaluate(hide, False)
    page.clock.run_for(100)
    s = synced(page, "tab shown")
    assert s["playing"] and 0 < s["position"] - a["position"] < .3, ("no jump after a hidden tab", a["position"], s["position"])
    # Play to the end: map, pack, Share My Card, then the card page ignores Space and
    # Watch Again plays from the start with the Pause icon.
    seek(page, page.evaluate("window.rewindPlayback().recapAt") - .2)
    page.clock.run_for(800)
    assert page.evaluate("window.rewindPlayback().map")
    page.keyboard.press("Space")
    assert page.evaluate("window.rewindPlayback().map"), "Space in the map must not reach the replay"
    skip_story(page)
    page.clock.run_for(400)
    close_share_if_open(page)
    s = synced(page, "card page")
    assert not s["playing"] and s["finished"], s
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Space")
    after = synced(page, "Space on the card page")
    assert not after["playing"] and after["position"] == s["position"], ("Space on the card page must not play", after)
    page.locator("#again").click()
    s = synced(page, "Watch Again")
    assert s["playing"] and s["position"] < 1, s
    page.locator("#play").click()
    frozen(page, "paused after Watch Again")
    page.close()
    # Nothing covers Play: the opening band, a held band, an agent's tip, at four sizes.
    for width, height in ((1440, 900), (1280, 800), (390, 844), (844, 390)):
        page = browser.new_page(viewport={"width": width, "height": height})
        page.clock.install()
        page.goto(file.as_uri())
        page.locator("#start").click()
        page.mouse.move(0, 0)
        clear = "()=>{const b=document.getElementById('play'),r=b.getBoundingClientRect();return [[.5,.5],[.25,.5],[.75,.5]].every(([x,y])=>b.contains(document.elementFromPoint(r.x+r.width*x,r.y+r.height*y)))}"
        page.clock.run_for(600)
        assert page.evaluate(clear), ((width, height), "the opening band covers Play")
        at(page, held["position"] - .05)
        page.locator("#play").click()
        page.clock.run_for(800)
        assert page.evaluate("window.rewindPlayback().milestoneActive")
        assert page.evaluate(clear), ((width, height), "a band covers Play")
        page.locator("#milestone-skip").click()
        page.clock.run_for(400)
        hit = page.locator(".agent-hit").first
        if hit.count() and hit.is_visible():
            hit.hover(force=True)
            page.clock.run_for(100)
            assert page.evaluate(clear), ((width, height), "an agent's tip covers Play")
        page.close()
    print("Play/Pause: held clicks and taps toggle, Space toggles once from any replay control and never presses it, "
          "held Space toggles once, pause freezes position, counters and the band timer, icon and label in sync "
          "after skip, seek, speed, hidden tab and Watch Again, nothing covers Play at four sizes passed")


def check_hover_holds(browser):
    """Hovering a band holds the story; leaving resumes it. Hovering or
    focusing an agent shows its tip and the replay keeps playing.
    The opening band is the exception: hovering it never holds, so it shows no
    outline and no hint."""
    harnesses = ("claude", "codex", "pi", "opencode", "gemini", "copilot", "cursor")
    end = len(harnesses) * 20
    data = {
        "version": 1, "demo": True, "start": 0, "end": end, "issues": {}, "usageNote": "", "links": [],
        "sessions": [
            {"id": harness, "harness": harness, "start": i * 20, "end": end,
             "events": [{"at": at, "kind": "usage", "model": "example", "input": 100}
                        for at in (i * 20, end)]}
            for i, harness in enumerate(harnesses)],
    }
    fixture = ROOT / "out/browser-hover-hold.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.clock.install()
    page.goto(fixture.as_uri())
    page.locator("#start").click()
    page.mouse.move(0, 0)
    page.clock.run_for(1800)
    assert page.locator("#milestone.cinematic").is_visible()
    box = page.locator("#milestone-card").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    elapsed = page.evaluate("window.rewindPlayback().milestoneElapsed")
    page.clock.run_for(300)
    assert not page.evaluate("window.rewindPlayback().milestoneHeld"), "the opening band never holds"
    assert not page.locator("#milestone-card").evaluate("el => el.classList.contains('held')")
    assert page.locator("#milestone-card").evaluate("el => getComputedStyle(el).outlineStyle") == "none"
    assert page.evaluate("window.rewindPlayback().milestoneElapsed") > elapsed, "its timer keeps running"
    page.mouse.move(0, 0)
    position = lambda: page.evaluate("window.rewindSnapshot().position")
    play = lambda: page.evaluate("document.getElementById('play').click()")
    arrivals = [m for m in page.evaluate("window.rewindPacing().milestones") if m["kind"] == "harness"]
    # A band that does not pause the story (a later arrival) still holds while hovered.
    play()
    seek(page, arrivals[2]["position"] - .05)
    play()
    page.clock.run_for(150)
    assert page.evaluate("window.rewindPlayback().milestoneActive")
    page.clock.run_for(300)
    moving = position()
    page.clock.run_for(300)
    assert position() > moving, "this band lets the story run on"
    box = page.locator("#milestone-card").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.clock.run_for(50)
    before, elapsed = position(), page.evaluate("window.rewindPlayback().milestoneElapsed")
    page.clock.run_for(1000)
    assert position() == before, "hovering a band holds the story"
    assert page.evaluate("window.rewindPlayback().milestoneElapsed") == elapsed
    page.mouse.move(0, 0)
    page.clock.run_for(300)
    assert position() > before, "leaving the band resumes the story"
    # An agent: hover, then keyboard focus.
    play()
    seek(page, (arrivals[4]["position"] + arrivals[5]["position"]) / 2)
    play()
    page.clock.run_for(200)
    assert not page.evaluate("window.rewindSnapshot().milestoneActive")
    hit = page.locator(".agent-hit").first
    box = hit.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.clock.run_for(50)
    assert page.locator("#agent-tip").is_visible()
    # Hovering or focusing an agent never pauses the replay.
    before = position()
    page.clock.run_for(400)
    assert position() > before and page.evaluate("window.rewindPlayback().playing"), "hovering an agent must not pause the replay"
    page.mouse.move(0, 0)
    play()
    seek(page, (arrivals[4]["position"] + arrivals[5]["position"]) / 2)
    play()
    page.clock.run_for(100)
    hit = page.locator(".agent-hit").first
    hit.evaluate("b => b.focus()")
    page.clock.run_for(50)
    assert page.locator("#agent-tip").is_visible()
    before = position()
    page.clock.run_for(400)
    assert position() > before and page.evaluate("window.rewindPlayback().playing"), "focusing an agent must not pause the replay"
    hit.evaluate("b => b.blur()")
    page.close()
    print("Hover holds the reading card on every band; hovering or focusing an agent never pauses the replay passed")


def check_systems_counter(browser):
    """The live Lime counter counts systems. It follows the first use of each
    counted system and ends exactly at the export's systemCount; an app tool and a
    place on this computer never count. The identity data behind the logins still
    follows idn (written by rewind.write_html) and ends at its count."""
    data = {
        "version": 1, "demo": True, "start": 0, "end": 300, "issues": {}, "usageNote": "", "links": [],
        "sessions": [
            {"id": "a", "harness": "claude", "start": 0, "end": 300, "events": [
                {"at": 0, "kind": "usage", "model": "example", "input": 10, "access": ["Other tools"], "via": {"Other tools": "connector"}},
                {"at": 60, "kind": "usage", "model": "example", "input": 10, "access": ["Shell"], "via": {"Shell": "local"}},
                {"at": 200, "kind": "usage", "model": "example", "input": 10, "access": ["Other connectors"], "via": {"Other connectors": "connector"}},
                {"at": 300, "kind": "usage", "model": "example", "input": 10}]},
        ],
    }
    fixture = ROOT / "out/browser-systems-counter.html"
    rewind.write_html(data, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(fixture.as_uri())
    page.locator("#start").click()
    page.locator("#play").click()
    exported = page.evaluate("JSON.parse(document.getElementById('rewind-data').textContent).identities.systemCount")
    assert exported == 1, exported
    names = sorted(x["name"] for x in page.evaluate("window.rewindSnapshot().identityList"))
    assert names == [rewind.UNNAMED_CONNECTOR, "Your user account"], names
    marks = [e["p"] for e in page.evaluate("window.rewindAgentTrace('agent-0001').events")]

    def at(p):
        seek(page, p)
        page.wait_for_timeout(60)
        return page.evaluate("window.rewindSnapshot()")

    snap = at(marks[0] + .01)
    assert snap["systems"] == snap["displayedSystems"] == 0, "an app tool is not a system"
    assert page.evaluate("[document.getElementById('systems').textContent,document.getElementById('systems-label').textContent]") == ["0", "systems"]
    snap = at(max(0, marks[1] - .05))
    assert snap["identities"] == 0, "an app tool is not an identity"
    snap = at(marks[1] + .01)
    assert snap["identities"] == 1
    assert snap["systems"] == snap["displayedSystems"] == 0, "the shell on this computer is not a system"
    snap = at(marks[2] - .05)
    assert snap["systems"] == 0, snap["systems"]
    snap = at(marks[2] + .01)
    assert snap["systems"] == snap["displayedSystems"] == 1, snap["systems"]
    assert page.evaluate("[document.getElementById('systems').textContent,document.getElementById('systems-label').textContent]") == ["1", "system"]
    duration = page.evaluate("window.rewindPlayback().duration")
    snap = at(duration)
    assert snap["systems"] == snap["displayedSystems"] == snap["totalSystems"] == exported, snap
    assert snap["identities"] == snap["totalIdentities"] == 2, snap
    assert page.locator("#recap-systems-count").inner_text() == "1"
    assert page.locator("#recap-local-bars .recap-row").count() == 2
    page.close()
    print("Live systems counter follows first use of counted systems and ends at systemCount; app tools and local places never count passed")


# Records what the replay canvas draws: line segments with their dash, and every Path2D
# filled or stroked (a logo is drawn from its path data).
DRAW_RECORDER = """{
  window.__seg=null;window.__paths=null;
  const Native=window.Path2D;
  window.Path2D=class extends Native{constructor(d){super(d);this.__d=typeof d==='string'?d:null;}};
  const P=CanvasRenderingContext2D.prototype,mv=P.moveTo,ln=P.lineTo,fl=P.fill,st=P.stroke;
  P.moveTo=function(x,y){if(window.__seg&&this.canvas.id==='universe')this.__from=[x,y];return mv.call(this,x,y);};
  P.lineTo=function(x,y){if(window.__seg&&this.canvas.id==='universe'&&this.__from){
    window.__seg.push({a:this.__from,b:[x,y],dash:this.getLineDash()});this.__from=[x,y];}
    return ln.call(this,x,y);};
  const rec=(ctx,args)=>{if(window.__paths&&ctx.canvas.id==='universe'&&args[0]&&args[0].__d)window.__paths.push(args[0].__d);};
  P.fill=function(...a){rec(this,a);return fl.apply(this,a);};
  P.stroke=function(...a){rec(this,a);return st.apply(this,a);};
}"""


def check_no_ring(browser, file):
    """The replay has no access ring. The systems are on the map after
    the replay, so no system logo, "+N" node, dotted agent-to-logo line or system button
    is drawn during the replay; the Lime counter and the access list stay."""
    import json, re
    data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])
    counted = [k for k, v in data["identities"]["systems"].items() if v["counted"]]
    for width, height in ((1440, 900), (390, 844), (844, 390)):
        context = browser.new_context(viewport={"width": width, "height": height}, bypass_csp=True)
        context.add_init_script(DRAW_RECORDER)
        page = context.new_page()
        page.goto("about:blank")
        page.goto(file.as_uri())
        wait_ready(page)
        logos = set(page.evaluate("names => names.map(n => { const i = RewindLogos.accessIcon(n); return i.d || null; }).filter(Boolean)",
                                  [{"Git remotes": "Git", "Other connectors": "Other MCP tools"}.get(n, n) for n in counted]))
        assert logos, "system logos have path data"
        page.locator("#start").click()
        if page.evaluate("window.rewindPlayback().playing"):
            page.locator("#play").click()
        recap = page.evaluate("window.rewindPlayback().recapAt")
        drawn, dotted = set(), 0
        for k in range(1, 21):
            page.evaluate("window.__seg=[];window.__paths=[]")
            seek(page, recap * k / 21)
            page.wait_for_timeout(30)
            got = page.evaluate("(()=>{const r={seg:window.__seg,paths:window.__paths};window.__seg=null;window.__paths=null;return r;})()")
            drawn |= set(got["paths"]) & logos
            dotted += sum(1 for s in got["seg"] if s["dash"] == [2, 5])
        assert not drawn, (width, "a system logo is drawn in the replay")
        assert not dotted, (width, "a dotted agent-to-logo line is drawn")
        snap = page.evaluate("window.rewindSnapshot()")
        assert "accessRing" not in snap and page.locator(".system-hit").count() == 0, (width, "no ring and no system buttons")
        # The counter and the list stay.
        assert snap["systems"] == snap["totalSystems"] == data["identities"]["systemCount"], snap["systems"]
        assert page.locator("#systems").is_visible() and page.locator("#access-bars .access-pill").count() >= 1
        context.close()
    print("No access ring in the replay: no system logos, +N, dotted lines or system buttons; counter and list stay passed")


def map_export(file):
    import json, re
    return json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                file.read_text(encoding="utf-8"), re.S)[1])


def map_facts(data):
    """First and last reach, reaches per agent, the way that first reached each place and
    the agents behind each way, for every access label, from the export's events."""
    first, last, reach, first_way, ways = {}, {}, {}, {}, {}
    events = sorted(((e, s["id"]) for s in data["sessions"] for e in s["events"]), key=lambda x: (x[0]["at"], x[1]))
    for e, sid in events:
        for name in e.get("access") or []:
            first[name] = min(first.get(name, e["at"]), e["at"])
            last[name] = max(last.get(name, e["at"]), e["at"])
            reach.setdefault(name, {}).setdefault(sid, 0)
            reach[name][sid] += 1
            way = (e.get("via") or {}).get(name)
            if way in ("connector", "cli", "local", "web"):
                first_way.setdefault(name, way)
                ways.setdefault(name, {}).setdefault(way, set()).add(sid)
    return first, last, reach, first_way, ways


MAP_WAY_NAMES = {"connector": "Connector", "cli": "Command line", "local": "This computer", "web": "Web"}


def way_text(via):
    order = ("connector", "cli", "local", "web")
    names = [MAP_WAY_NAMES[c] if i == 0 else MAP_WAY_NAMES[c].lower()
             for i, c in enumerate(sorted([c for c in order if via.get(c, 0) > 0], key=lambda c: (-via[c], order.index(c))))]
    return "".join(names) if len(names) < 2 else ", ".join(names[:-1]) + " and " + names[-1]


def utc_day(t):
    import datetime
    d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def map_page(browser, file, width, height, hash_="#map", reduced=False):
    context = browser.new_context(viewport={"width": width, "height": height}, bypass_csp=True,
                                  reduced_motion="reduce" if reduced else "no-preference")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("about:blank")
    page.clock.install()
    page.goto(file.as_uri() + hash_)
    page.clock.run_for(600)
    return context, page, errors


def meet(a, b, pad=0):
    return a["x"] < b["x"] + b["w"] + pad and b["x"] < a["x"] + a["w"] + pad and \
        a["y"] < b["y"] + b["h"] + pad and b["y"] < a["y"] + a["h"] + pad


DOM_BOXES = """() => [...document.querySelectorAll('#map .map-top > *, #map .map-nav .map-hint, #map .map-actions > *')]
  .filter(el=>el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden'&&el.getBoundingClientRect().width>2)
  .map(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,name:el.id||el.className};})"""


def assert_map_layout(page, m, where):
    """Nothing on the map sits on anything else, and all of it is on screen."""
    w, h = page.viewport_size["width"], page.viewport_size["height"]
    boxes = [dict(m["you"], name="You")]
    for st in m["stations"]:
        boxes.append(dict(st["box"], name=f"logo {st['key']}"))
        boxes.append(dict(st["labelBox"], name=f"label {st['key']}"))
    for i, a in enumerate(boxes):
        assert a["x"] >= 0 and a["y"] >= 0 and a["x"] + a["w"] <= w + .5 and a["y"] + a["h"] <= h + .5, (where, "off screen", a)
        for b in boxes[i + 1:]:
            if a["name"].split(" ", 1)[1:] == b["name"].split(" ", 1)[1:]:
                continue
            assert not meet(a, b, 1), (where, "overlap", a, b)
    dom = page.evaluate(DOM_BOXES)
    assert dom, where
    for a in boxes:
        for b in dom:
            assert not meet(a, b), (where, "under the bar or the buttons", a, b)
    # The dot rings sit in empty space: never on You, a node or a label, and at least
    # 80 px from any node, so they never read as loading spinners.
    for r in m["rings"]:
        ring = {"x": r["x"] - r["R"] * 1.6, "y": r["y"] - r["R"] * 1.6, "w": r["R"] * 3.2, "h": r["R"] * 3.2}
        assert r["R"] == (11 if w > 720 else 8), (where, r)
        for b in boxes + dom:
            assert not meet(ring, b), (where, "a dot ring under content", r, b)
        for st in m["stations"]:
            hb = st["hitBox"]
            assert not meet(ring, {"x": hb["x"] - 79, "y": hb["y"] - 79, "w": hb["w"] + 158, "h": hb["h"] + 158}), (where, "a dot ring near a node", r, st["key"])


HEADER_GEOMETRY = """() => {
  const pick = el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return {x: r.x, y: r.y, w: r.width, h: r.height, size: cs.fontSize, weight: cs.fontWeight, spacing: cs.letterSpacing, shown: r.width > 0 && cs.display !== 'none'}; };
  return {replay: {bar: pick(document.querySelector('header')), logo: pick(document.querySelector('header .brand svg')),
                   divider: pick(document.querySelector('header .divider')), title: pick(document.querySelector('header > .product-name'))},
          map: {bar: pick(document.querySelector('#map .map-top')), logo: pick(document.querySelector('#map-brand svg')),
                divider: pick(document.querySelector('#map .map-divider')), title: pick(document.getElementById('map-title'))}}; }"""


def segments_cross(a, b):
    def d(p, q, r):
        return (q["x"] - p["x"]) * (r["y"] - p["y"]) - (q["y"] - p["y"]) * (r["x"] - p["x"])
    for j in range(len(a) - 1):
        for k in range(len(b) - 1):
            p1, p2, p3, p4 = a[j], a[j + 1], b[k], b[k + 1]
            d1, d2, d3, d4 = d(p3, p4, p1), d(p3, p4, p2), d(p1, p2, p3), d(p1, p2, p4)
            if ((d1 > 1e-6 and d2 < -1e-6) or (d1 < -1e-6 and d2 > 1e-6)) and ((d3 > 1e-6 and d4 < -1e-6) or (d3 < -1e-6 and d4 > 1e-6)):
                return True
    return False


def check_access_map(browser, file):
    """The access map. It opens after
    the replay and before the pack, and with #map, under the replay's own header. One
    curved line per counted system leaves one split under You; nodes hang on an arc,
    rank 1 in the middle and lowest, the next ones alternating outward and rising; line
    weight follows the count; labels never overlap at 1280x800, 1440x900 and 1920x1080
    with 3, 6, 9, 10 and 12 systems; phones use one column. Growth never stalls; the
    card docks beside its node without covering it, its label or its line; an agent
    lights its systems; the idle pulse runs after the growth and never under reduced
    motion; the title counts the map's places, which equal the export's systemCount."""
    def setup(source):
        data = map_export(source)
        first, last, reach, first_way, ways = map_facts(data)
        days = {}
        for s in data["sessions"]:
            for e in s["events"]:
                for name in e.get("access") or []:
                    days.setdefault(name, set()).add(e["at"] - (e["at"] % 86400))
        return data, first, last, reach, ways, days

    def check_layout(m, where, data, days):
        systems = data["identities"]["systems"]
        counted = sorted([k for k, v in systems.items() if v["counted"] and v["agents"] > 0],
                         key=lambda k: (-systems[k]["agents"], -len(days.get(k, ())), k.lower(), k))
        # The title's count is the map's own and equals the export's.
        assert m["places"] == len(counted) == data["identities"]["systemCount"], (where, m["places"], len(counted), data["identities"]["systemCount"])
        st = m["stations"]
        shown = [s for s in st if s["kind"] == "system"]
        more = [s for s in st if s["kind"] == "more"]
        assert [s["name"] for s in shown] == counted[:len(shown)], (where, "rank order", [s["name"] for s in shown])
        # Desktop and short landscape (a compact Chandelier) hold 12; phones 8.
        assert m["cap"] == (12 if m["mode"] in ("desktop", "short") else 8) and len(st) <= m["cap"], (where, m["cap"], len(st))
        if len(counted) > len(shown):
            assert len(more) == 1 and st[-1]["kind"] == "more" and len(counted) - len(shown) >= 2, (where, "+N more stands for two or more")
            assert sorted(more[0]["hidden"]) == sorted(counted[len(shown):]) and more[0]["w"] == 1, where
        else:
            assert not more, where
        # Weight follows the count: w = wLo + (wHi - wLo) * sqrt((c - 1) / (max - 1)).
        top = max(s["agents"] for s in shown)
        for s in shown:
            t = 1 if top <= 1 else ((s["agents"] - 1) / (top - 1)) ** .5
            assert abs(s["w"] - (m["wLo"] + (m["wHi"] - m["wLo"]) * t)) < 1e-6 and abs(s["alpha"] - (.55 + .45 * t)) < 1e-6, (where, s["key"], s["w"])
            # The number counts agents and sub-agents, so the label says "used it".
            assert s["count"] == f"{s['agents']:,}" and s["rest"] == " used it", (where, s["key"])
        # One line per item, all from one split point, ending at its node; none cross.
        for s in st:
            assert abs(s["pts"][0]["x"] - m["cx"]) < .01 and abs(s["pts"][0]["y"] - m["splitY"]) < .01, (where, s["key"], "from the split")
        for i, a in enumerate(st):
            for b in st[i + 1:]:
                assert not segments_cross(a["pts"][2:], b["pts"][2:]), (where, "lines cross", a["key"], b["key"])
        if m["layout"] == "chandelier":
            n = len(st)
            mid = (n - 1) // 2 if n % 2 else n // 2 - 1
            assert st[0]["slot"] == mid, (where, "rank 1 in the middle", st[0]["slot"])
            assert st[0]["y"] >= max(s["y"] for s in st) - 1e-6, (where, "rank 1 lowest")
            for s in st[1:]:
                assert abs(s["slot"] - mid) >= 1 or s["slot"] == mid + 1, where
            # Alternating outward: right, left, right... after the middle.
            order = [s["slot"] for s in st]
            if n % 2:
                expect = [mid] + [x for k in range(1, n) for x in (mid + k, mid - k)][:n - 1]
            else:
                expect = [mid, mid + 1] + [x for k in range(1, n) for x in (mid + 1 + k, mid - k)][:n - 2]
            assert order == expect, (where, order, expect)
            # Even spacing; the arc rises toward the edges.
            xs = sorted(s["x"] for s in st)
            assert all(abs((xs[i + 1] - xs[i]) - m["colW"]) < .01 for i in range(len(xs) - 1)), (where, "even spacing")
            by_slot = sorted(st, key=lambda s: s["slot"])
            c = (n - 1) / 2
            for a, b in zip(by_slot, by_slot[1:]):
                if b["slot"] <= c:
                    assert b["y"] >= a["y"] - 1e-6, (where, "rising to the left edge")
                elif a["slot"] >= c:
                    assert b["y"] <= a["y"] + 1e-6, (where, "rising to the right edge")
            # Every line arrives at its node's top, straight down.
            for s in st:
                end, before = s["pts"][-1], s["pts"][-2]
                assert abs(end["x"] - s["x"]) < .01 and abs(end["y"] - (s["y"] - s["r"])) < .01 and abs(end["x"] - before["x"]) < .5 * abs(end["y"] - before["y"]), (where, s["key"], "arrives at the node top, straight down")
            # Short landscape is a compact Chandelier with a shallow drop.
            assert min(s["y"] for s in st) - m["splitY"] >= (100 if m["mode"] == "desktop" else 28), (where, "edge nodes well below the split")
        else:
            # Phones: one column, ranks top-down, all on the right.
            assert all(s["side"] == 1 for s in st) and [s["y"] for s in st] == sorted(s["y"] for s in st), where
            assert len({round(s["x"], 2) for s in st}) == 1, where

    plans = [(file, ((1440, 900), (1280, 800), (1920, 1080), (390, 844), (844, 390)))]
    plans.append((counts_fixture("skew10", MAP_SETS["skew10"]), ((1440, 900), (1280, 800), (1920, 1080), (390, 844))))
    for key in ("three", "six", "twelve"):
        plans.append((counts_fixture(key, MAP_SETS[key]), ((1280, 800), (1440, 900), (1920, 1080))))
    for source, sizes in plans:
        data, first, last, reach, ways, days = setup(source)
        systems = data["identities"]["systems"]
        labels = {s["id"]: s["label"] for s in data["sessions"]}
        roles = {s["id"]: s.get("role") for s in data["sessions"]}
        for width, height in sizes:
            where = (source.stem, width, height)
            desktop = width > 720 and height > 500
            short = height <= 500 and width > height
            full = source is file or source.stem.endswith("skew10")
            context, page, errors = map_page(browser, source, width, height)
            m = page.evaluate("window.rewindMap()")
            assert m["open"] and m["from"] == "hash" and not m["finished"] and page.locator("#map").is_visible(), where
            assert m["layout"] == ("chandelier" if desktop or short else "column"), (where, m["layout"])
            assert m["title"] == "Your access map" and m["hint"] == "", (where, m["title"])
            # The replay's own header: bar height, logo, divider and title type.
            hdr = page.evaluate(HEADER_GEOMETRY)
            r_, p_ = hdr["replay"], hdr["map"]
            assert abs(r_["bar"]["h"] - p_["bar"]["h"]) < .5 or width <= 400, (where, "header height", r_["bar"], p_["bar"])
            assert abs(r_["logo"]["w"] - p_["logo"]["w"]) < .5 and abs(r_["logo"]["x"] - p_["logo"]["x"]) < .5, (where, "logo", r_["logo"], p_["logo"])
            assert r_["divider"]["shown"] == p_["divider"]["shown"], (where, "divider")
            if width > 400:
                assert (r_["title"]["size"], r_["title"]["weight"], r_["title"]["spacing"]) == (p_["title"]["size"], p_["title"]["weight"], p_["title"]["spacing"]), (where, r_["title"], p_["title"])
                assert abs(r_["title"]["x"] - p_["title"]["x"]) < .5, (where, "title position", r_["title"]["x"], p_["title"]["x"])
            check_layout(m, where, data, days)
            # Growth never stalls: total drawn share climbs every 50 ms until all lines are in.
            prev, flat, t0 = None, 0, m["t"]
            for _ in range(400):
                s = page.evaluate("window.rewindMap()")
                if prev is not None:
                    assert s["progress"] >= prev[1] - 1e-9, (where, "growth went back")
                    flat = flat + (s["t"] - prev[0]) if s["progress"] - prev[1] < 1e-6 else 0
                    assert flat <= .15 + 1e-6, (where, "growth stalls", s["t"], s["progress"])
                prev = (s["t"], s["progress"])
                if s["progress"] >= 1 + len(s["stations"]) - 1e-9:
                    break
                page.clock.run_for(50)
            # Rank order: rank 1 lights first.
            lights = [st["lightAt"] for st in s["stations"]]
            assert lights == sorted(lights), (where, "rank order growth")
            page.clock.run_for(int((m["duration"] + .5) * 1000))
            m = page.evaluate("window.rewindMap()")
            assert m["finished"] and all(st["shown"] for st in m["stations"]), where
            assert page.locator("#map-next").inner_text().strip() == "Continue" and page.locator("#map-again").inner_text().strip() == "Watch The Map Again"
            assert m["title"] == f"Your agents reached {plural(m['places'], 'system', 'systems')}", (where, m["title"])
            touch = page.evaluate("!matchMedia('(hover: hover)').matches")
            assert m["hint"] == f"Each number counts agents and sub-agents. {'Tap' if touch else 'Click'} a system to see how and when.", (where, m["hint"])
            assert page.locator(".map-hit").count() == len(m["stations"]), where
            assert_map_layout(page, m, where)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (where, "no sideways scroll")
            # The idle pulse runs once the map is whole.
            pulsed = 0
            for _ in range(80):
                page.clock.run_for(100)
                pulsed = max(pulsed, page.evaluate("window.rewindMap().pulses"))
                if pulsed:
                    break
            assert pulsed, (where, "the idle pulse runs")
            page.screenshot(path=str(ROOT / f"out/browser-map-{source.stem}-{width}x{height}.png"))
            if not full and width != 1440:
                assert not errors, errors
                context.close()
                continue
            # The card: docked beside its node, never over it, its label or its line. On
            # desktop the most used systems' cards are shown whole (never scrolled, their agent
            # list in view; an outer node can need a scroll, see check_map_card_docking). It takes a
            # clear spot (no other system under it) when one holds the whole card; only when
            # none does may it sit over dimmed neighbours. A notch only when level with its node.
            for station in [st for st in m["stations"] if st["kind"] == "system"][:4 if desktop else 1]:
                hit = page.locator(".map-hit").nth(m["stations"].index(station))
                hit.click()
                page.clock.run_for(50)
                card = page.evaluate("window.rewindMap().card")
                assert card and card["name"] == station["full"], (where, card)
                box = card["box"]
                assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["w"] <= width + .5 and box["y"] + box["h"] <= height + .5, (where, box)
                assert not meet(box, station["box"]) and not meet(box, station["labelBox"]), (where, "the card covers its node or label")
                if desktop:
                    assert not any(box["x"] - 4 <= p["x"] <= box["x"] + box["w"] + 4 and box["y"] - 4 <= p["y"] <= box["y"] + box["h"] + 4 for p in station["pts"]), (where, "the card covers its line")
                    half = max(station["r"], station["labelBox"]["w"] / 2) + 16
                    assert card["notch"] in ("notch-left", "notch-right", "notch-up"), (where, card["notch"])
                    if card["notch"] == "notch-up":
                        assert abs(box["y"] - (station["labelBox"]["y"] + station["labelBox"]["h"] + 14)) < 1, (where, "docked under its label")
                    else:
                        near = station["x"] - half - (box["x"] + box["w"]) if card["notch"] == "notch-right" else box["x"] - (station["x"] + half)
                        level = box["y"] <= station["y"] <= box["y"] + box["h"]
                        assert abs(near) < 1 and box["w"] >= 200, (where, "docked beside its node", near, card["notch"])
                        assert level or not card["notchShown"], (where, "a notch only on a card level with its node")
                    assert not card["scrolls"], (where, station["full"], "the card is shown whole on desktop")
                    shown = page.evaluate("""() => {const c=document.getElementById('map-card').getBoundingClientRect();
                        const rows=[...document.querySelectorAll('#map-card-agents .map-agent')];
                        return rows.length>0&&rows.every(r=>{const b=r.getBoundingClientRect();return b.top>=c.top-.5&&b.bottom<=c.bottom+.5;});}""")
                    assert shown, (where, station["full"], "the agent list is in view")
                    others = [o for o in m["stations"] if o is not station and o.get("hitBox")]
                    covered = [o["full"] for o in others if meet(box, o["hitBox"])]
                    assert not covered or card["spots"]["clear"] == 0, (where, station["full"], "covers", covered, "though a clear spot holds the card")
                assert card["rows"] == [["Reached through", way_text(systems[station["name"]]["via"])], ["Agents and sub-agents", f"{station['agents']:,}"],
                                        ["First reached", utc_day(first[station["name"]])], ["Last reached", utc_day(last[station["name"]])]], (where, card["rows"])
                n_days = len(days[station["name"]])
                assert card["daysNote"] == f"Reached on {plural(n_days, 'day', 'days')}" and card["dayMarks"] == n_days, (where, card["daysNote"])
                busiest = [labels[sid] for sid, _ in sorted(reach[station["name"]].items(), key=lambda x: (-x[1], x[0]))[:3]]
                assert card["agents"] == busiest, (where, card["agents"], busiest)
                page.keyboard.press("Escape")
                assert page.locator("#map-card").is_hidden()
            system = next(st for st in m["stations"] if st["kind"] == "system")
            hit = page.locator(".map-hit").first
            hit.click()
            page.clock.run_for(50)
            busiest = page.evaluate("window.rewindMap().card.agents")
            agent = page.locator(".map-agent").first
            agent.click()
            page.clock.run_for(50)
            lit = page.evaluate("window.rewindMap()")
            sid = next(k for k, v in labels.items() if v == busiest[0])
            counted = {k for k, v in systems.items() if v["counted"]}
            assert lit["lit"] == busiest[0] and agent.get_attribute("aria-pressed") == "true", (where, lit["lit"])
            assert sorted(lit["litNames"]) == sorted(k for k, v in reach.items() if sid in v and k in counted), (where, "the systems that agent reached")
            assert agent.locator("small").inner_text() == ("sub-agent" if roles[sid] == "subagent" else "agent")
            assert lit["card"]["compact"] == (width <= 720), (where, "phones fold the card to the lit agent")
            agent.click()
            page.clock.run_for(50)
            assert page.evaluate("window.rewindMap().lit") is None
            page.keyboard.press("Escape")
            assert page.locator("#map-card").is_hidden() and page.evaluate("window.rewindMap().open"), where
            assert page.evaluate("document.activeElement.getAttribute('aria-label')") == hit.get_attribute("aria-label")
            # Keyboard: a visible focus ring on the canvas; Enter opens the card, focus goes in.
            page.keyboard.press("Tab")
            page.keyboard.press("Shift+Tab")
            assert page.evaluate("window.rewindMap().focus") == system["key"], (where, "keyboard focus shows on the map")
            page.keyboard.press("Enter")
            page.clock.run_for(50)
            assert page.evaluate("window.rewindMap().card")["name"] == system["full"], where
            assert page.evaluate("document.activeElement.id") == "map-card-name", (where, "focus moves into the card")
            page.keyboard.press("Escape")
            # Hover lifts a node.
            hb = system["hitBox"]
            page.mouse.move(hb["x"] + hb["w"] / 2, hb["y"] + hb["h"] / 2)
            page.clock.run_for(50)
            assert page.evaluate("window.rewindMap().hover") == system["key"], where
            page.mouse.move(2, height - 2)
            more = next((st for st in m["stations"] if st["kind"] == "more"), None)
            if more:
                page.locator(".map-hit").nth(len(m["stations"]) - 1).click()
                page.clock.run_for(50)
                items = page.evaluate("[...document.querySelectorAll('#map-card-agents li')].map(li=>li.getAttribute('aria-label'))")
                unit = lambda n: "agent or sub-agent" if n == 1 else "agents and sub-agents"
                assert items == [f"{SHOWN_NAME.get(k, k)}: used by {systems[k]['agents']:,} {unit(systems[k]['agents'])}" for k in more["hidden"]], (where, items)
                page.keyboard.press("Escape")
            assert_no_banned(page.locator("#map").inner_text(), f"map {where}")
            page.locator("#map-again").click()
            page.clock.run_for(50)
            m = page.evaluate("window.rewindMap()")
            assert not m["finished"] and m["t"] < .3 and page.locator("#map-skip").is_visible(), where
            page.keyboard.press("Escape")
            assert not page.evaluate("window.rewindMap().open") and page.evaluate("window.rewindStory().open"), (where, "Skip opens the pack")
            page.keyboard.press("Escape")
            page.clock.run_for(4000)
            assert page.locator("#recap").is_visible() and not page.locator("#share-dialog").evaluate("d=>d.open"), (where, "#map never opens Share My Card")
            assert not errors, errors
            context.close()
    # Playing into the end opens the map, Continue opens the pack.
    context, page, errors = map_page(browser, file, 1440, 900, hash_="")
    page.locator("#start").click()
    seek(page, page.evaluate("window.rewindPlayback().recapAt") - .3)
    if not page.evaluate("window.rewindPlayback().playing"):
        page.locator("#play").click()
    page.clock.run_for(1200)
    m = page.evaluate("window.rewindMap()")
    assert m["open"] and m["from"] == "replay" and not page.evaluate("window.rewindPlayback().story"), "the replay ends on the map"
    assert page.evaluate("document.querySelector('.shell').inert"), "the replay waits, out of reach"
    page.clock.run_for(int(m["duration"] * 1000) + 500)
    page.locator("#map-next").click()
    assert not page.evaluate("window.rewindMap().open") and page.evaluate("window.rewindStory().open"), "Continue opens the pack"
    assert not errors, errors
    context.close()
    # Reduced motion: the finished map at once, still ground, no idle pulse.
    context, page, errors = map_page(browser, file, 1440, 900, reduced=True)
    m = page.evaluate("window.rewindMap()")
    assert m["finished"] and m["t"] == m["duration"] and all(st["shown"] for st in m["stations"]), "reduced motion shows the final map"
    assert m["hint"] == "Each number counts agents and sub-agents. Click a system to see how and when." and page.locator("#map-hint").is_visible(), m["hint"]
    assert page.locator(".map-hit").count() == len(m["stations"]) and page.locator("#map-next").is_visible() and page.locator("#map-again").is_hidden()
    first_pixels = page.locator("#map-canvas").evaluate("c=>c.toDataURL()")
    for _ in range(30):
        page.clock.run_for(300)
        assert page.evaluate("window.rewindMap().pulses") == 0, "no idle pulse under reduced motion"
    assert page.locator("#map-canvas").evaluate("c=>c.toDataURL()") == first_pixels, "reduced motion: the map stands still"
    assert page.evaluate("getComputedStyle(document.getElementById('map')).animationName") == "none"
    assert not errors, errors
    context.close()
    # The card page's Access tab reopens it; it goes back to the card page.
    context, page, errors = map_page(browser, file, 1440, 900, hash_="#recap")
    button = page.locator("#open-map")
    assert button.is_visible() and button.inner_text().strip() == "Show The Access Map"
    # The map button leads the Access panel.
    assert page.evaluate("document.getElementById('recap-access-panel').firstElementChild.id") == "open-map"
    button.click()
    page.clock.run_for(100)
    m = page.evaluate("window.rewindMap()")
    assert m["open"] and m["from"] == "card" and page.locator("#map-skip").inner_text() == "Back To My Card", m["from"]
    page.clock.run_for(int(m["duration"] * 1000) + 300)
    assert page.locator("#map-next").inner_text().strip() == "Back To My Card"
    page.locator("#map-next").click()
    page.clock.run_for(100)
    assert not page.evaluate("window.rewindMap().open") and not page.evaluate("window.rewindStory().open"), "back to the card page"
    assert page.locator("#recap").is_visible() and page.evaluate("document.activeElement.id") == "open-map"
    assert "After the replay, a map shows each system your agents reached, with the most used in the middle. Click one to see how and when." in page.locator("#about").text_content()
    page.evaluate("window.RewindAssets.open()")
    text = page.locator("#assets").inner_text()
    assert "Dotted line to a logo" not in text and "Access map lines" in text, "Assets explain the map lines"
    assert not errors, errors
    context.close()
    # The map sits outside .shell; the video paints it as its own layer (video.js).
    context, page, errors = map_page(browser, file, 1440, 900, hash_="")
    assert page.evaluate("!document.querySelector('.shell').contains(document.getElementById('map'))")
    context.close()
    context = browser.new_context(viewport={"width": 1920, "height": 1080}, bypass_csp=True)
    context.add_init_script("window.REWIND_EXPORT=true")
    page = context.new_page()
    page.goto("about:blank")
    page.goto(file.as_uri() + "#map")
    page.wait_for_timeout(300)
    # In an export a hash or the card page never opens it ...
    assert not page.evaluate("window.rewindPlayback().map") and page.locator("#map").is_hidden(), "no map from a hash in an export"
    context.close()
    # ... the replay reaching its end does: the map, held finished, then the
    # pack, then the share pop-up and the card page, all on the video clock,
    # with the planned lengths.
    context = browser.new_context(viewport={"width": 1920, "height": 1080}, bypass_csp=True)
    context.add_init_script("window.REWIND_EXPORT=true")
    page = context.new_page()
    page.goto("about:blank")
    page.goto(file.as_uri())
    page.wait_for_timeout(300)
    run = page.evaluate("""() => {
        document.getElementById('start').click();
        const parts = window.rewindVideoParts(), seen = [], frames = {map: 0, pack: 0, share: 0, card: 0};
        let tick = 0, map = null;
        while (!window.rewindPlayback().finished && tick < 30 * 600) {
            window.rewindRenderFrame(1 + tick * 1000 / 30); tick++;
            const p = window.rewindPlayback();
            if (p.part) frames[p.part]++;
            if (p.part && seen.at(-1) !== p.part) seen.push(p.part);
            if (p.part === 'map') map = window.rewindMap();
        }
        return {parts, seen, frames, from: map && map.from, title: map && map.title, finished: map && map.finished,
                places: map && map.places, open: window.rewindMap().open, story: window.rewindStory().open,
                share: document.getElementById('share-dialog').open, endcard: !document.getElementById('endcard').classList.contains('hidden'),
                recap: !document.getElementById('recap').classList.contains('hidden'), done: window.rewindPlayback().finished};
    }""")
    systems = page.evaluate("JSON.parse(document.getElementById('rewind-data').textContent).identities.systemCount")
    assert run["seen"] == ["map", "pack", "share", "card"] and run["from"] == "video" and run["done"], run
    assert run["finished"] and run["places"] == systems and run["title"] == f"Your agents reached {systems:,} {'system' if systems == 1 else 'systems'}", run
    assert abs(run["frames"]["map"] / 30 - run["parts"]["map"]) <= 1 / 30 + 1e-6, run
    for part in ("pack", "share", "card"):
        assert abs(run["frames"][part] / 30 - run["parts"][part]) <= 1 / 30 + 1e-6, (part, run)
    assert not run["open"] and not run["story"] and not run["share"], "all close before the card page"
    assert run["recap"] and not run["endcard"], "the video ends on the card page, with no end card"
    context.close()
    print("Access map (Chandelier): replay header, rank 1 middle and lowest alternating outward, one line per system from one split, "
          "no crossings, weight by count, no label overlaps at 3 desktop sizes with 3/6/9/10/12 systems, phone column, steady growth, "
          "card docking, agent lit, keyboard, idle pulse (none under reduced motion), title equals places and systemCount, export only after the replay passed")


def check_map_card_docking(browser, file):
    """The Chandelier: for every node at 1280x800, 1366x768, 1440x900 and
    1920x1080, its card stays inside the screen and never covers its own node, its label
    or its line. With an agent lit, the card covers no lit system when a clean spot
    exists (checked on the demo: Slack, then Codex 008)."""
    def inside(box, pts):
        return [p for p in pts if box["x"] - 2 <= p["x"] <= box["x"] + box["w"] + 2 and box["y"] - 2 <= p["y"] <= box["y"] + box["h"] + 2]

    sources = [file, counts_fixture("skew10", MAP_SETS["skew10"]), counts_fixture("three", MAP_SETS["three"])]
    checked = 0
    for source in sources:
        for width, height in ((1280, 800), (1366, 768), (1440, 900), (1920, 1080)):
            where = (source.stem, width, height)
            context, page, errors = map_page(browser, source, width, height)
            m = page.evaluate("window.rewindMap()")
            page.clock.run_for(int((m["duration"] + .5) * 1000))
            m = page.evaluate("window.rewindMap()")
            # A little bigger on big screens; few systems get wider slots and a shallower arc.
            assert abs(m["scale"] - min(1.2, max(1, min(width / 1440, height / 900)))) < 1e-9, (where, m["scale"])
            n = len(m["stations"])
            factor = .22 if n <= 4 else .30 if n <= 6 else .38
            assert m["depth"] <= factor * m["fieldH"] + .5, (where, "arc depth", m["depth"], m["fieldH"])
            for i, st in enumerate(m["stations"]):
                page.locator(".map-hit").nth(i).click()
                page.clock.run_for(40)
                box = page.evaluate("window.rewindMap().card.box")
                assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["w"] <= width + .5 and box["y"] + box["h"] <= height + .5, (where, st["key"], box)
                assert not meet(box, st["box"]), (where, st["key"], "the card covers its node")
                assert not meet(box, st["labelBox"]), (where, st["key"], "the card covers its label")
                assert not inside(box, st["pts"]), (where, st["key"], "the card covers its line", inside(box, st["pts"])[:2])
                # Shown whole, unless no whole card clears its own node, label and line there.
                shown = page.evaluate("window.rewindMap().card")
                assert not shown["scrolls"] or shown["spots"] and shown["spots"].get("whole") is False, (where, st["key"], "a desktop card is shown whole", shown["spots"])
                page.keyboard.press("Escape")
                checked += 1
            if source is file and width == 1440:
                # Slack, then its busiest agent: the card must not hide a lit system.
                slack = next(i for i, st in enumerate(m["stations"]) if st["name"] == "Slack")
                page.locator(".map-hit").nth(slack).click()
                page.clock.run_for(40)
                agents = page.locator(".map-agent")
                for a in range(agents.count()):
                    agents.nth(a).click()
                    page.clock.run_for(40)
                    s = page.evaluate("window.rewindMap()")
                    box = s["card"]["box"]
                    lit = [st for st in s["stations"] if st["name"] in set(s["litNames"]) and st["name"] != "Slack"]
                    covered = [st["key"] for st in lit if meet(box, st["hitBox"]) or inside(box, st["pts"])]
                    spots = s["card"]["spots"]
                    # It takes the spot covering the fewest lit systems; none when a clean spot exists.
                    assert spots and spots["chosenLit"] == spots["leastLit"], (where, s["lit"], spots)
                    if spots["leastLit"] == 0:
                        assert not covered, (where, s["lit"], "the card covers a lit system", covered)
                    agents.nth(a).click()
                    page.clock.run_for(40)
                page.screenshot(path=str(ROOT / "out/browser-map-card-lit.png"))
            assert not errors, errors
            context.close()
    print(f"Map card docking: {checked} cards at 1280x800, 1366x768, 1440x900 and 1920x1080 never cover their node, label or line; "
          "lit systems stay clear; scale and arc depth passed")


def counts_fixture(name, counts):
    """Invented history where each system is reached by exactly the given number of
    agents (one session each), across different days. Built by the real exporter, so
    systemCount and the system summary agree as they do on real data."""
    sessions = []
    day = 86400
    top = max(counts.values())
    for k in range(top):
        at = 1_780_000_000 + k * day
        events = [{"at": at, "kind": "usage", "model": "example", "input": 100, "access": ["Shell"], "via": {"Shell": "local"}}]
        for j, (system, c) in enumerate(counts.items()):
            if k < c:
                via = "cli" if system in ("Git remotes", "Remote hosts", "AWS") else "connector"
                events.append({"at": at + 60 * (j + 1), "kind": "usage", "model": "example", "input": 10, "access": [system], "via": {system: via}})
        sessions.append({"id": f"invented-{name}-{k:03}", "harness": "claude" if k % 3 else "codex", "start": at, "end": at + 3600, "events": events})
    data = {"version": 1, "demo": True, "start": sessions[0]["start"], "end": sessions[-1]["end"] + 3600, "issues": {}, "usageNote": "",
            "links": [], "sessions": sessions}
    fixture = ROOT / f"out/browser-map-{name}.html"
    rewind.write_html(data, fixture)
    return fixture


MAP_SETS = {
    "skew10": {"Git remotes": 15, "Other connectors": 11, "Slack": 8, "GitHub": 4, "Snowflake": 3, "Google Calendar": 2,
               "Remote hosts": 2, "Confluence": 1, "Salesforce": 1, "Google Sheets": 1},
    "three": {"Git remotes": 9, "Slack": 4, "GitHub": 1},
    "six": {"Git remotes": 20, "Slack": 12, "GitHub": 7, "Snowflake": 5, "Google Drive": 2, "Zoom": 1},
    "twelve": {"Git remotes": 24, "Other connectors": 17, "Slack": 12, "GitHub": 9, "Snowflake": 6, "Google Calendar": 4,
               "Remote hosts": 3, "Confluence": 2, "Salesforce": 2, "Google Sheets": 1, "Linear": 1, "Notion": 1},
}


def many_systems_fixture():
    """Invented history with more systems than the map shows, every way in, and locals."""
    names = ["AWS", "Asana", "Atlassian", "Azure", "Confluence", "Figma", "GitHub", "GitLab", "Gmail", "Google Calendar",
             "Google Drive", "HubSpot", "Jira", "Linear", "Notion", "Salesforce", "Slack", "Snowflake", "Zoom"]
    day = 86400
    sessions = []
    for i in range(24):
        at = 1_780_000_000 + i * 3 * day
        events = []
        for k in range(1 + i % 4):
            name = names[(i * 3 + k) % len(names)]
            via = "cli" if name in ("AWS", "Azure", "GitLab") else "connector"
            events.append({"at": at + k * 600, "kind": "usage", "model": "example", "input": 100,
                           "access": [name, "Shell", "Web"] if k == 0 else [name],
                           "via": {name: via, "Shell": "local", "Web": "web"} if k == 0 else {name: via}})
        events.append({"at": at + 3600, "kind": "usage", "model": "example", "input": 10, "access": ["Files"], "via": {"Files": "local"}})
        sessions.append({"id": f"invented-{i:03}", "harness": "claude" if i % 2 else "codex", "start": at, "end": at + 3600, "events": events})
    data = {"version": 1, "demo": True, "start": sessions[0]["start"], "end": sessions[-1]["end"], "issues": {}, "usageNote": "",
            "links": [], "sessions": sessions}
    fixture = ROOT / "out/browser-map-many.html"
    rewind.write_html(data, fixture)
    return fixture


def check_round11(browser, file):
    """Copy, the crew card, one-line persona
    names, the pack header, dialogs, panel fades, See All growth and phone fixes."""
    data = map_export(file)
    agents = sum(1 for x in data["sessions"] if x.get("role") != "subagent")
    subs = sum(1 for x in data["sessions"] if x.get("role") == "subagent")
    # The pack: the replay's header, the crew card in the counters' words, short card backs.
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto("about:blank")
    page.goto(file.as_uri() + "#story")
    wait_ready(page)
    page.locator("#story-next").click()
    assert page.evaluate("window.rewindStory().state") == "open"
    assert page.locator(".story-title").inner_text() == "Your Pack"
    brand = page.locator("#story-brand svg").bounding_box()
    assert abs(brand["width"] - 120) < 1 and abs((brand["y"] + brand["height"] / 2) - 48) < 4, brand
    stats = page.evaluate("[...document.querySelectorAll('.pcard-crew .pcard-face .pcard-stat')].map(li=>[li.querySelector('.full').textContent,li.children[1].textContent])")
    assert [k for k, _ in stats] == ["Agents started", "Sub-agents started", "AI tokens"], stats
    assert stats[0][1] == f"{agents:,}" and stats[1][1] == f"{subs:,}", (stats, agents, subs)
    assert "with" not in page.locator(".pcard-crew .pcard-face").inner_text()
    heads = page.evaluate("[...document.querySelectorAll('.pcard-list-head')].map(p=>[...p.children].map(c=>c.textContent))")
    assert ["By model", "AI tokens"] in heads and ["Outside this computer", "Agents and sub-agents"] in heads, heads
    assert page.evaluate("getComputedStyle(document.querySelector('.pcard-why-rule')).borderRadius") == "10px"
    rules = page.evaluate("[...document.querySelectorAll('.pcard-why-rule')].map(r=>r.textContent)")
    assert rules and all(len(r) <= 26 for r in rules), rules
    page.close()
    # The card page name is one line, desktop and phone. The persona card
    # name may take two lines, never three, never wider than the card, never under the pill.
    for persona_id in ("supernova", "conductor", "prism", "pulsar", "original"):
        forced = ROOT / f"out/browser-r11-{persona_id}.html"
        rewind.write_html(rewind.demo_data(persona_id), forced)
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
            page.goto("about:blank")
            page.goto(forced.as_uri() + "#story")
            wait_ready(page)
            page.locator("#story-next").click()
            lines = page.evaluate("""() => ['story-persona-name','finale-persona-name'].map(id=>{const el=document.getElementById(id);
                const box=el.parentElement.getBoundingClientRect(),r=el.getBoundingClientRect(),fs=parseFloat(getComputedStyle(el).fontSize);
                return {id,one:!r.height||r.height<fs*1.9,two:!r.height||r.height<fs*2.2,wide:el.scrollWidth<=el.clientWidth+1,
                  inside:!r.width||(r.left>=box.left-1&&r.right<=box.right+1),ws:getComputedStyle(el).whiteSpace};})""")
            rare, page_name = lines
            assert rare["two"] and rare["wide"] and rare["inside"], (persona_id, width, lines)
            assert page_name["one"] and page_name["ws"] == "nowrap", (persona_id, width, lines)
            if persona_id == "original":
                assert page.locator("#story-persona-name").inner_text() == "The Galaxy"
            page.close()
    # The card page: dialogs, the Access panel (map button first, bottom fade), copy.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto("about:blank")
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    panel = page.locator("#recap-access-panel")
    assert panel.evaluate("el=>el.firstElementChild.id") == "open-map"
    if panel.evaluate("el=>el.scrollHeight>el.clientHeight+2"):
        assert panel.evaluate("el=>el.classList.contains('fades')"), "a panel with more below fades"
        panel.evaluate("el=>{el.scrollTop=el.scrollHeight;el.dispatchEvent(new Event('scroll'));}")
        page.wait_for_timeout(100)
        assert not panel.evaluate("el=>el.classList.contains('fades')"), "no fade at the bottom"
    open_share(page)
    dialog = page.evaluate("""() => {const d=document.getElementById('share-dialog'),b=getComputedStyle(d,'::backdrop');
        return {border:getComputedStyle(d).borderTopWidth,filter:b.backdropFilter||b.webkitBackdropFilter,bg:b.backgroundColor};}""")
    # No backdrop blur (it slowed copying the card); A 96% Natural backdrop.
    assert dialog["border"] == "1px" and dialog["filter"] in ("none", "", None) and dialog["bg"] == "rgba(238, 237, 231, 0.96)", dialog
    # Nothing behind the pop-up redraws while it is open.
    page.evaluate("""() => {window.__uni=0;const P=CanvasRenderingContext2D.prototype,f=P.fillRect,c=P.clearRect;
        P.fillRect=function(...a){if(this.canvas.id==='universe'||this.canvas.id==='map-canvas')window.__uni++;return f.apply(this,a);};
        P.clearRect=function(...a){if(this.canvas.id==='universe'||this.canvas.id==='map-canvas')window.__uni++;return c.apply(this,a);};}""")
    page.wait_for_timeout(500)
    assert page.evaluate("window.__uni") == 0, "the replay canvas redraws under the share pop-up"
    assert "That is all" not in page.locator("#share-dialog").inner_text()
    assert page.locator('#post-with [data-post="text"]').text_content() == "Text Only"
    # The 9:16 story keeps the platforms' safe area: every word and picture drawn on the
    # card (the logo, the product name, the photo band and every line of text) sits between
    # y 250 and 1670; the bands above and below are plain Black.
    page.evaluate("""() => {window.__draws=[];const P=CanvasRenderingContext2D.prototype,ft=P.fillText,di=P.drawImage;
        P.fillText=function(t,x,y){if(this.canvas.id==='share-card'&&this.canvas.height===1920)window.__draws.push({kind:'text',t:String(t),y,size:parseFloat(this.font.match(/(\\d+(?:\\.\\d+)?)px/)[1])});return ft.apply(this,arguments);};
        P.drawImage=function(img,...a){if(this.canvas.id==='share-card'&&this.canvas.height===1920){const y=a.length>=8?a[5]:a[1],h=a.length>=8?a[7]:a.length>=4?a[3]:img.height;window.__draws.push({kind:'image',y,h});}return di.call(this,img,...a);};}""")
    page.locator("#format-story").click()
    page.wait_for_timeout(600)
    assert page.locator("#share-card").evaluate("c=>c.height") == 1920
    draws = page.evaluate("window.__draws")
    assert draws and any(d["kind"] == "text" for d in draws) and any(d["kind"] == "image" for d in draws), draws[:5]
    outside = [d for d in draws if (d["kind"] == "text" and (d["y"] - d["size"] < 250 or d["y"] + d["size"] * .3 > 1670))
               or (d["kind"] == "image" and (d["y"] < 250 or d["y"] + d["h"] > 1670))]
    assert not outside, outside[:5]
    close_share(page)
    about = page.locator("#about").text_content()
    for line in ("Agents reach systems with logins: a connector login or a command-line login. These are non-human identities.",
                 "Share opens LinkedIn or X with a short post of counts. Nothing is sent until you click.",
                 "Browser control means a browser an agent drives with a tool. Ordinary web pages do not count.",
                 "Only git push counts as using your Git credentials."):
        assert line in about, line
    assert "Pull, fetch and clone still reach Git remotes" not in about
    assert "AI tokens, not access tokens." in page.locator("#recap-models-toggle").inner_text() or \
        page.locator("#recap-models-note").inner_text().startswith("Across")
    # The space names, all eleven, in About.
    for name in ("The Red Giant", "The Satellite", "The Constellation", "The Eclipse", "The Supernova",
                 "The Orbiter", "The Moon", "The Galaxy"):
        assert name in page.locator("#persona-rules").text_content(), name
    page.close()
    # See All grows the panel down toward the timeline, never onto it.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto("about:blank")
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#start").click()
    seek(page, page.evaluate("window.rewindPlayback().recapAt") * .8)
    page.wait_for_timeout(300)
    if page.locator("#access-more").is_visible():
        before = page.locator("aside").bounding_box()
        page.locator("#access-more").click()
        page.wait_for_timeout(200)
        after = page.locator("aside").bounding_box()
        rail = page.locator(".time-field").bounding_box()
        assert page.evaluate("document.querySelector('aside').classList.contains('access-open')")
        assert after["y"] + after["height"] >= before["y"] + before["height"], (before, after)
        assert after["y"] + after["height"] < rail["y"], (after, rail)
        page.locator("#access-more").click()
        assert not page.evaluate("document.querySelector('aside').classList.contains('access-open')")
    page.close()
    # Phone: the About title clears the close button; the card page buttons sit on Black;
    # an agent tip docks under the header, clear of the stats panel.
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto("about:blank")
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    assert page.evaluate("getComputedStyle(document.querySelector('#about h2')).paddingRight") == "56px"
    assert page.evaluate("getComputedStyle(document.querySelector('.finale-actions')).paddingTop") == "28px"
    page.goto("about:blank")
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#start").click()
    seek(page, page.evaluate("window.rewindPlayback().recapAt") - 3)
    page.wait_for_timeout(300)
    tip = page.evaluate("""() => {const b=document.querySelector('.agent-hit:not(.system-hit)');if(!b)return null;b.focus();
        const t=document.getElementById('agent-tip').getBoundingClientRect(),a=document.querySelector('aside').getBoundingClientRect();
        const header=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--header'));
        return {top:t.top,bottom:t.bottom,asideTop:a.top,header,vh:innerHeight};}""")
    if tip:
        assert abs(tip["top"] - (tip["header"] + 8)) < 2 and tip["bottom"] <= tip["asideTop"], tip
        assert tip["bottom"] - tip["top"] <= tip["vh"] * .45 + 1, tip
    page.close()
    print("crew card, short rule chips, one-line names, pack header, dialogs, panel fade, See All growth, phone fixes passed")


def check_qa11(browser, file):
    """QA pass: copy stays instant under the share pop-up, counters land on
    the export totals as the map opens, the pack's Share My Card always shares, phone
    map cards stay off their own line, short landscape shows the whole map, one-day
    ranges, unwrapped map buttons, a focus trap in the map, and one tie order."""
    data = map_export(file)
    total_tokens = page_total = None
    # Counters equal the export's totals the moment the map opens.
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto("about:blank")
    page.goto(file.as_uri())
    wait_ready(page)
    page.locator("#start").click()
    recap = page.evaluate("window.rewindPlayback().recapAt")
    seek(page, recap - .4)
    if not page.evaluate("window.rewindPlayback().playing"):
        page.locator("#play").click()
    for _ in range(200):
        if page.evaluate("window.rewindPlayback().map"):
            break
        page.wait_for_timeout(10)
    got = page.evaluate("""() => {const s=window.rewindSnapshot();return {tokens:document.getElementById('tokens').textContent,
        agents:document.getElementById('sessions').textContent,helpers:document.getElementById('helpers').textContent,
        total:s.totalTokens,a:s.agents,h:s.helpers,map:window.rewindPlayback().map};}""")
    assert got["map"], got
    assert got["tokens"] == f"{got['total']:,}" and got["agents"] == f"{got['a']:,}" and got["helpers"] == f"{got['h']:,}", got
    page.close()
    # The pack's final button opens the share pop-up, from #story and from #map too.
    for hash_ in ("#story", "#map"):
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page.goto("about:blank")
        page.goto(file.as_uri() + hash_)
        wait_ready(page)
        if hash_ == "#map":
            nxt = page.locator("#map-next")
            (nxt if nxt.is_visible() else page.locator("#map-skip")).click()
        page.locator("#story-next").click()
        assert page.evaluate("window.rewindStory().state") == "open", hash_
        assert page.locator("#story-next").inner_text().strip() == "Share My Card"
        page.locator("#story-next").click()
        page.wait_for_timeout(200)
        assert page.locator("#share-dialog").evaluate("d=>d.open"), (hash_, "Share My Card opens the share pop-up")
        page.close()
    # Phone: the card never covers its node, its label or its own line, for every node.
    context, page, errors = map_page(browser, file, 390, 844)
    m = page.evaluate("window.rewindMap()")
    page.clock.run_for(int(m["duration"] * 1000) + 400)
    stations = page.evaluate("window.rewindMap().stations")
    lower = None
    for i, st in enumerate(stations):
        page.locator(".map-hit").nth(i).click()
        page.clock.run_for(60)
        card = page.locator("#map-card").bounding_box()
        box = {"x": card["x"], "y": card["y"], "w": card["width"], "h": card["height"]}
        meets_ = lambda a, b: a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]
        assert not meets_(box, st["box"]) and not meets_(box, st["labelBox"]), (st["key"], box)
        if st["kind"] != "more":
            on_line = [p for p in st["pts"] if box["x"] - 2 <= p["x"] <= box["x"] + box["w"] + 2 and box["y"] - 2 <= p["y"] <= box["y"] + box["h"] + 2]
            assert not on_line, (st["key"], "the card covers its own line", box)
        if i == len(stations) - 2:
            lower = st["key"]
        page.keyboard.press("Escape")
        page.clock.run_for(60)
    assert not errors, errors
    context.close()
    # Short landscape: a compact Chandelier with at least 7 systems placed.
    context, page, errors = map_page(browser, file, 844, 390)
    m = page.evaluate("window.rewindMap()")
    placed = [s for s in m["stations"] if s["kind"] == "system"]
    assert m["layout"] == "chandelier" and (len(placed) == m["places"] or len(placed) >= 7), (m["layout"], len(placed), m["places"])
    context.close()
    # 1280 x 800: Watch The Map Again stays on one line; Tab never leaves the map.
    context, page, errors = map_page(browser, file, 1280, 800)
    m = page.evaluate("window.rewindMap()")
    page.clock.run_for(int(m["duration"] * 1000) + 400)
    again = page.evaluate("""() => {const b=document.getElementById('map-again');const r=b.getBoundingClientRect();
        return {h:r.height,text:b.innerText.trim(),lines:Math.round((b.scrollHeight-parseFloat(getComputedStyle(b).paddingTop)-parseFloat(getComputedStyle(b).paddingBottom))/parseFloat(getComputedStyle(b).lineHeight||20))};}""")
    assert again["text"] == "Watch The Map Again" and again["h"] <= 52, again
    for _ in range(40):
        page.keyboard.press("Tab")
        assert page.evaluate("document.getElementById('map').contains(document.activeElement)"), "Tab stays in the map"
    for _ in range(5):
        page.keyboard.press("Shift+Tab")
        assert page.evaluate("document.getElementById('map').contains(document.activeElement)"), "Shift+Tab stays in the map"
    context.close()
    # One tie order: the card page, the pack and the share card follow the map.
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.goto("about:blank")
    page.goto(file.as_uri() + "#map")
    wait_ready(page)
    map_order = [s["name"] for s in page.evaluate("window.rewindMap().stations") if s["kind"] == "system"]
    page.goto("about:blank")
    page.goto(file.as_uri() + "#recap")
    wait_ready(page)
    card_order = page.evaluate("[...document.querySelectorAll('#recap-access-bars .recap-row')].map(r=>r.getAttribute('aria-label').split(':')[0])")
    shown = lambda n: {"Other connectors": "Other Claude connectors", "Agents": "Other agents"}.get(n, n)
    assert card_order[:len(map_order)] == [shown(n) for n in map_order], (card_order, map_order)
    page.close()
    # One day of history reads "on Nov 10, 2026", never "from Nov 10 to Nov 10".
    one = {"version": 1, "demo": True, "start": 1788998400, "end": 1789002000, "issues": {}, "usageNote": "", "links": [],
           "sessions": [{"id": "a", "harness": "claude", "start": 1788998400, "end": 1789002000, "events": [
               {"at": 1788998400, "kind": "usage", "model": "claude-sonnet", "input": 10},
               {"at": 1789002000, "kind": "usage", "model": "claude-sonnet", "input": 10}]}]}
    fixture = ROOT / "out/browser-one-day.html"
    rewind.write_html(one, fixture)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto("about:blank")
    page.goto(fixture.as_uri() + "#recap")
    wait_ready(page)
    summary = page.locator("#recap-summary").inner_text()
    assert re.fullmatch(r"Your coding agents on [A-Z][a-z]{2} \d{1,2}, \d{4}\.", summary), summary
    assert " to " not in page.locator("#intro-range").text_content().split("About")[0], page.locator("#intro-range").text_content()
    page.close()
    print("QA 11: counters land on totals at the map, pack shares, phone cards off their line, short landscape map, one-day range, map buttons, focus trap, one tie order passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="also check an explicitly supplied cached replay")
    parser.add_argument("--skip-profiles", action="store_true",
                        help="skip the rank and badge gallery checks (they track profile.js names)")
    parser.add_argument("--chrome", type=Path, help="optional browser executable; defaults to Playwright Chromium")
    args = parser.parse_args()
    demo = ROOT / "out/browser-demo.html"
    rewind.write_html(rewind.demo_data(), demo)
    files = [demo]
    if args.replay:
        files.append(args.replay.resolve())
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **launch_options(args.chrome))
        check_smoothing_and_pause(browser)
        check_auto_playback(browser)
        check_cinematic_arrivals(browser)
        check_pulse_and_cursor(browser)
        check_guided_motion(browser)
        check_coverage(browser)
        check_systems_counter(browser)
        check_no_ring(browser, demo)
        check_start_to_band(browser, demo)
        check_access_map(browser, demo)
        check_map_card_docking(browser, demo)
        check_hover_holds(browser)
        check_skip_band(browser, demo)
        check_play_pause(browser, demo)
        check_unnamed_connectors(browser, demo)
        check_round3(browser, demo)
        check_card_page(browser, demo)
        check_story(browser, demo)
        check_round5b(browser, demo)
        check_round6(browser, demo)
        check_round6_review(browser, demo)
        check_v14(browser, demo)
        check_round11(browser, demo)
        check_qa11(browser, demo)
        if not args.skip_profiles:
            check_profiles(browser)
        page = browser.new_page(viewport={"width": 1440, "height": 960}, device_scale_factor=1)
        for file in files:
            name = file.stem
            check_launch_preview(browser, file)
            result = check(page, file, ROOT / f"out/{name}-fullscreen.png")
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(ROOT / f"out/{name}-mobile.png"))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
            page.set_viewport_size({"width": 1440, "height": 960})
            # A short desktop keeps both counters visible and scrolls model bars.
            page.set_viewport_size({"width": 1174, "height": 602})
            seek(page, page.evaluate("window.rewindPlayback().recapAt") - .1)
            aside = page.locator("aside").bounding_box()
            rail = page.locator(".time-field").bounding_box()
            assert aside["y"] + aside["height"] < rail["y"] - 30
            assert page.locator("#models").evaluate(
                "el => el.scrollHeight <= el.clientHeight || getComputedStyle(el).overflowY === 'auto'")
            for width, height in ((1174, 602), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                for beat in page.evaluate("window.rewindPacing().milestones"):
                    seek(page, beat["position"])
                    check_timeline_labels(page)
            page.set_viewport_size({"width": 1440, "height": 960})
            print(f"{name}: {result['sessions']} agents, controls, fullscreen, "
                  "mobile, counters, clock and offline checks passed")
        browser.close()


if __name__ == "__main__":
    main()
