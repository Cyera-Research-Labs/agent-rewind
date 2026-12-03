"""Optional offline video verification using synthetic history only."""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import rewind
from scripts.browser_tools import launch_options


# Invented systems reached, so the video shows the access map (3 systems).
ACCESS = {"sender": {"Slack": "connector", "GitHub": "connector"}, "receiver": {"Slack": "connector"},
          "second": {"Snowflake": "cli"}, **{f"burst-{i}": {"Slack": "connector"} for i in range(3)}}


def fixture(path, message=True):
    def session(identity, harness, start):
        first = {"at": start, "kind": "usage", "model": f"example-{identity}",
                 "input": 10000, "output": 2000}
        if message and identity in ACCESS:
            first["access"] = list(ACCESS[identity])
            first["via"] = dict(ACCESS[identity])
        return {"id": identity, "harness": harness, "label": "Example",
                "start": start, "end": 20, "coverage": "transcript",
                "events": [first,
                           {"at": 20, "kind": "usage", "model": f"example-{identity}",
                            "input": 20000, "output": 3000}]}
    sessions = [session("sender", "claude", 0)]
    links = []
    if message:
        sessions += [session("receiver", "claude", 6), session("second", "codex", 8)]
        sessions += [session(f"burst-{i}", "claude", 9 + i / 4) for i in range(17)]
        links = [{"at": 15, "from": "sender", "to": "receiver"}]
        # Exercise the >90% transition with missing records on both sides.
        for s in sessions:
            s["start"] += 2 * rewind.WEEK
            s["end"] += 2 * rewind.WEEK
            for event in s["events"]:
                event["at"] += 2 * rewind.WEEK
        links[0]["at"] += 2 * rewind.WEEK
        for identity, at in (("older-missing", rewind.WEEK), ("later-missing", 2 * rewind.WEEK + 1)):
            sessions.append({"id": identity, "harness": "claude", "start": at, "end": at,
                             "coverage": "timing-only",
                             "events": [{"at": at, "kind": "activity", "model": "Unknown model"}]})
    data = rewind.finish(sessions, links, {}, True)
    if message:
        data["firstMessage"] = links[0]
    rewind.write_html(data, path)


def open_share(page):
    """Share My Card opens the share pop-up, where Save My Card and Save My Video sit."""
    page.locator("#open-share").click()
    assert page.locator("#share-dialog").evaluate("d=>d.open&&d.matches(':modal')")


def check_video(browser, source, output, webm=False, dpr=1, size=(390, 844), again=True):
    # A Retina screen (DPR 2) and a short window must make the same film.
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=dpr,
                                  accept_downloads=True, offline=True)
    page = context.new_page()
    errors, remote = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: remote.append(request.url)
            if request.url.startswith(("http:", "https:")) else None)
    # Export must advance even when its document is hidden by a background tab.
    page.add_init_script("""if(window!==top)
        Object.defineProperty(Document.prototype,'hidden',{get:()=>true});""")
    if webm:
        # Exercise the actual VP9 encoder when H.264 is unavailable.
        page.add_init_script("""{
            const support=VideoEncoder.isConfigSupported.bind(VideoEncoder);
            VideoEncoder.isConfigSupported=config=>config.codec.startsWith('avc1')
              ? Promise.resolve({supported:false,config}) : support(config);
        }""")
    page.add_init_script("""{
        const encode=VideoEncoder.prototype.encode;
        window.videoEvidence=[];
        VideoEncoder.prototype.encode=function(frame,options){
            const view=document.querySelector('iframe')?.contentWindow;
            if(view?.rewindSnapshot){
                const s=view.rewindSnapshot(),p=view.rewindPlayback();
                if(p.milestoneActive||p.position>=p.recapAt)window.videoEvidence.push({
                    time:frame.timestamp/1e6,
                    message:p.milestoneActive&&Math.abs(s.position-s.firstMessageAt)<.001,
                    coverage:p.milestoneActive&&s.coverageAt!==null&&Math.abs(s.position-s.coverageAt)<.001,
                    caption:view.document.getElementById('milestone-context').textContent,
                    modelsHighlighted:view.document.getElementById('models').classList.contains('spotlit'),
                    flying:s.flyingLinks,finished:p.finished,
                    captionOpacity:Number(view.document.getElementById('milestone-card').style.opacity||1),
                    recapVisible:p.position>=p.recapAt&&!p.milestoneActive,
                    recapOpacity:Number(view.document.querySelector('.recap-content').style.opacity||1),
                    tokens:s.tokens,displayed:s.displayedTokens,total:s.totalTokens,
                    rank:view.document.getElementById('rank-title').textContent,
                    endcard:!view.document.getElementById('endcard').classList.contains('hidden'),
                    recapShown:!view.document.getElementById('recap').classList.contains('hidden'),
                    beforeRecap:p.position<p.recapAt,
                    map:!!p.map||!view.document.getElementById('map').hidden,story:!!p.story,
                    part:p.part,partLength:p.partLength,
                    // The layer the frame paints, by video.js's own rule.
                    layer:!view.document.getElementById('map').hidden?'map':!view.document.getElementById('story').hidden?'story':'shell',
                    ...(()=>{
                        const d=view.document;
                        if(!d.getElementById('map').hidden){const m=view.rewindMap();
                            return {mapTitle:d.getElementById('map-title').textContent,mapNodes:m.stations.filter(s=>s.shown).length,
                                mapStations:m.stations.length,mapPlaces:m.places,mapFinished:m.finished,mapT:m.t,mapDuration:m.duration,
                                // Where the layout puts You and every node, in the 1920 x 1080 frame.
                                mapYou:m.finished?{x:m.youX,y:m.you.y+m.you.w/2,r:m.you.w/2}:null,
                                mapAt:m.finished?m.stations.map(s=>({x:s.x,y:s.y,r:s.r})):null};}
                        if(!d.getElementById('story').hidden){const c=[...d.querySelectorAll('#pack-cards .pcard')];
                            return {cards:c.map(x=>x.dataset.card),flipped:view.rewindStory().flipped,
                                faceUp:c.filter(x=>view.getComputedStyle(x.querySelector('.pcard-face')).opacity==='1'&&Number(x.style.opacity)===1).length,
                                packState:d.getElementById('story-stage').dataset.state,
                                crew:[...d.querySelectorAll('.pcard-crew .pcard-stat b')].map(b=>b.textContent),
                                crewLabel:d.querySelector('.pcard-crew').dataset.label,
                                accessNumber:d.querySelector('.pcard-access .pcard-number')?.textContent??null};}
                        return {};
                    })(),
                    // Buttons, hints and Skip in the painted map or pack.
                    partControls:['map','story'].flatMap(id=>{const el=view.document.getElementById(id);if(el.hidden)return [];
                        return [...el.querySelectorAll('button,.story-hint,.map-hint,.pcard-turn,.map-card')].filter(x=>x.getClientRects().length&&
                          view.getComputedStyle(x).visibility!=='hidden'&&x.textContent.trim()).map(x=>x.id||x.className);}),
                    parts:view.rewindVideoParts(),
                    shareOpen:view.document.getElementById('share-dialog').open,
                    shareOpacity:Number(view.document.getElementById('share-dialog').style.opacity||1),
                    closeShown:(()=>{const el=view.document.getElementById('close-share');
                      return el.getClientRects().length>0&&view.getComputedStyle(el).visibility!=='hidden';})(),
                    closePressed:view.document.getElementById('close-share').classList.contains('is-pressed'),
                    shareInView:(()=>{const r=view.document.getElementById('share-card').getBoundingClientRect();
                      return r.width>0&&r.left>=-1&&r.top>=-1&&r.right<=view.innerWidth+1&&r.bottom<=view.innerHeight+1;})(),
                    skipShown:(()=>{const el=view.document.getElementById('milestone-skip');
                      return !!el&&p.milestoneActive&&el.getClientRects().length>0&&view.getComputedStyle(el).visibility!=='hidden';})(),
                    controlsShown:['.finale-actions','.share-top-row','.format-toggle','.recap-actions','.share-how','.share-head p','#open-share','#again']
                      .filter(s=>{const el=view.document.querySelector(s);return el&&el.getClientRects().length&&view.getComputedStyle(el).visibility!=='hidden';}),
                    badges:['Mission Control','Scout','Night Watch','Comet'].filter(name=>(view.document.getElementById('profile-badges').textContent||'').includes(name))
                });
            }
            return encode.call(this,frame,options);
        };
    }""")
    page.goto(source.as_uri() + "#recap")
    parent_state = page.evaluate("window.rewindPlayback()")
    # Save My Video lives in the share pop-up that Share My Card opens.
    open_share(page)
    if not webm:
        page.locator("#download-video").click()
        page.locator("#cancel-video").click()
        page.locator("#cancel-video").wait_for(state="hidden", timeout=30000)
        assert page.locator("#video-status").inner_text().startswith("Video canceled")
        assert page.locator("iframe").count() == 0
        assert page.evaluate("window.rewindPlayback()") == parent_state
        page.evaluate("window.videoEvidence=[]")
    with page.expect_download(timeout=180000) as download:
        page.locator("#download-video").click()
    download.value.save_as(output)
    assert download.value.suggested_filename.endswith(".webm" if webm else ".mp4")
    assert page.evaluate("window.rewindPlayback()") == parent_state
    assert page.locator("iframe").count() == 0
    assert page.locator("#cancel-video").is_hidden()
    assert not errors, errors
    assert not remote, remote
    evidence = page.evaluate("window.videoEvidence")
    final = evidence[-1]
    assert final["finished"], "the video ends when the replay is finished"
    assert final["displayed"] == final["tokens"] == final["total"]
    assert final["rank"] == "Uncharted"
    assert final["badges"] == ([] if webm else ["Comet"]), "video must include the earned badge"
    # The share pop-up opens after the pack only, whole in the frame, with its buttons
    # hidden; the video ends on the card page with the pop-up closed.
    assert not any(row["shareOpen"] for row in evidence if row["beforeRecap"]), "no share card before the card page"
    check_parts(page, evidence, webm)
    assert not final["shareOpen"] and final["recapShown"], "the video ends on the card page"
    # The bands' Skip button never shows in a video.
    assert any(row["caption"] for row in evidence) and not any(row["skipShown"] for row in evidence), "Skip shows in the video"
    assert all(not row["controlsShown"] for row in evidence if row["shareOpen"]), \
        [row["controlsShown"] for row in evidence if row["controlsShown"]][:1]
    if not webm:
        message = [row for row in evidence if row["message"]]
        assert message and all(row["flying"] == 1 for row in message)
        assert any(0 < row["captionOpacity"] < 1 for row in message), "video must retain the caption fade"
        duration = page.evaluate("window.rewindPacing().milestones.find(m=>m.kind==='message').duration")
        assert 3.5 <= duration <= 8
        assert abs(message[-1]["time"] - message[0]["time"] - duration) < .1
        coverage = [row for row in evidence if row["coverage"]]
        assert coverage and all(row["modelsHighlighted"] for row in coverage)
        assert all(row["caption"].strip() for row in coverage)
        duration = page.evaluate("window.rewindPacing().milestones.find(m=>m.kind==='coverage').duration")
        assert abs(coverage[-1]["time"] - coverage[0]["time"] - duration) < .1
        assert page.evaluate("window.rewindSnapshot().usageCoverage.status") == "partial"
        if again:
            # The completed Blob remains downloadable without another render.
            with page.expect_download() as second:
                page.locator("#download-video").click()
            assert second.value.suggested_filename.endswith(".mp4")
            assert page.locator("iframe").count() == 0
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_name,width,height,r_frame_rate,nb_frames",
        "-of", "json", str(output)]))
    stream = probe["streams"][0]
    assert (stream["width"], stream["height"], stream["r_frame_rate"]) == (1920, 1080, "30/1"), probe
    assert stream["codec_name"] == ("vp9" if webm else "h264")
    # Two cover seconds, the replay up to the card page, the access map and the pack,
    # the share pop-up and the card page.
    parts = evidence[-1]["parts"]
    tail = parent_state["duration"] - parent_state["recapAt"]
    assert abs(parts["replay"] - (parent_state["estimatedPlaybackSeconds"] - tail)) < 1e-6, (parts, parent_state)
    expected = 2 + parts["replay"] + parts["map"] + parts["pack"] + parts["share"] + parts["card"]
    assert abs(float(probe["format"]["duration"]) - expected) < .3, probe
    # Decode every frame, detecting a malformed container or decoder setup.
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"], check=True)
    check_part_frames(output, evidence)
    if not webm:
        check_map_frame(output, evidence)
    output.with_suffix(".probe.json").write_text(json.dumps(probe, indent=2))
    output.with_suffix(".evidence.json").write_text(json.dumps(evidence, indent=2))
    context.close()
    print(f"{output.name}: offline download at {size[0]}x{size[1]} DPR {dpr}, 1080p/30 fps, decode, "
          "replay, map, pack, share pop-up and card page, exact totals and cleanup passed", flush=True)


def segment(row):
    """What a frame shows: the replay, the map, the pack (story), the share pop-up or the card page."""
    if row["layer"] != "shell":
        return row["layer"]
    if row["part"]:
        return row["part"]
    return "replay" if row["beforeRecap"] else "card"


def collapse(values):
    out = []
    for v in values:
        if not out or out[-1] != v:
            out.append(v)
    return out


def check_parts(page, evidence, webm):
    """After the replay the video shows the access map growing and held,
    then the pack opening and held with every card face up, then the end card. Lengths,
    counts and totals are the export's; no button, Skip or hint shows in any frame."""
    data = page.evaluate("JSON.parse(document.getElementById('rewind-data').textContent)")
    systems = data["identities"]["systemCount"]
    snap = page.evaluate("window.rewindSnapshot()")
    parts = evidence[-1]["parts"]
    fps = 30
    order = collapse(segment(row) for row in evidence)
    maps = [row for row in evidence if row["layer"] == "map"]
    packs = [row for row in evidence if row["layer"] == "story"]
    assert all(not row["beforeRecap"] for row in maps + packs), "map and pack come after the replay"
    assert all(row["partControls"] == [] for row in maps + packs), \
        [row["partControls"] for row in maps + packs if row["partControls"]][:1]
    if webm:
        # No counted systems: no map; the pack still shows (two cards).
        assert systems == 0 and parts["map"] == 0 and not maps, (systems, parts)
        assert order == ["replay", "story", "share", "card"], order
    else:
        assert systems == 3, systems
        assert order == ["replay", "map", "story", "share", "card"], order
        assert all(row["part"] == "map" for row in maps)
        # The planned length (read by the length check) is the length the map played.
        assert all(abs(row["partLength"] - parts["map"]) < 1e-6 for row in maps), (maps[0]["partLength"], parts["map"])
        assert abs(len(maps) / fps - parts["map"]) <= 1 / fps + 1e-6, (len(maps), parts["map"])
        title = f"Your agents reached {systems:,} {'system' if systems == 1 else 'systems'}"
        growing = [row for row in maps if not row["mapFinished"]]
        done = [row for row in maps if row["mapFinished"]]
        assert growing and all(row["mapTitle"] == "Your access map" for row in growing)
        assert any(0 < row["mapNodes"] < row["mapStations"] for row in growing), "the nodes light one after another"
        assert [row["mapNodes"] for row in maps] == sorted(row["mapNodes"] for row in maps), "nodes never go out"
        assert all(row["mapTitle"] == title and row["mapPlaces"] == systems for row in done), done[:1]
        assert all(row["mapNodes"] == row["mapStations"] == min(systems, 12) for row in done), done[:1]
        assert len(done) >= parts["mapHold"] * fps - 1, f"the finished map holds {len(done) / fps:.2f} s"
        # Growth runs on the video clock: the map's own clock reaches its end on time.
        assert abs(done[0]["mapT"] - done[0]["mapDuration"]) < 1e-6
    cards = 2 if webm else 3
    assert all(row["part"] == "pack" for row in packs)
    assert abs(len(packs) / fps - parts["pack"]) <= 1 / fps + 1e-6, (len(packs), parts["pack"])
    assert packs[0]["cards"] == ["crew", "persona", "access"][:cards], packs[0]["cards"]
    assert packs[0]["packState"] == "sealed" and packs[0]["faceUp"] == 0
    assert any(0 < row["faceUp"] < cards for row in packs), "the cards turn one after another"
    up = [row for row in packs if row["faceUp"] == cards and row["flipped"] == cards]
    assert len(up) >= parts["packHold"] * fps - 1, f"all cards face up for {len(up) / fps:.2f} s"
    assert packs[-1]["faceUp"] == cards and packs[-1]["packState"] == "open"
    # The crew card's numbers are the export's totals.
    agents = sum(1 for s in data["sessions"] if s.get("role") != "subagent")
    subs = len(data["sessions"]) - agents
    last = packs[-1]
    assert last["crew"][:2] == [f"{agents:,}", f"{subs:,}"], last["crew"]
    assert f"{snap['totalTokens']:,} AI tokens" in last["crewLabel"], last["crewLabel"]
    if not webm:
        assert last["accessNumber"] == f"{systems:,}", last["accessNumber"]
        # The count-up starts at 0 and ends on the export's number.
        counts = [int(row["accessNumber"].replace(",", "")) for row in packs if row["flipped"] == 3]
        assert counts == sorted(counts) and counts[-1] == systems
    # The share pop-up with the share card for about 2 s, then its close
    # (X) is pressed, then the card page for about 3 s. No end card.
    shares = [row for row in evidence if row["part"] == "share"]
    cards_page = [row for row in evidence if row["part"] == "card"]
    assert abs(len(shares) / fps - parts["share"]) <= 1 / fps + 1e-6, (len(shares), parts["share"])
    assert abs(len(cards_page) / fps - parts["card"]) <= 1 / fps + 1e-6, (len(cards_page), parts["card"])
    assert parts["card"] >= 3 and 2 <= parts["shareShow"] <= parts["share"], parts
    assert all(row["shareOpen"] and row["shareInView"] and row["closeShown"] and not row["controlsShown"] for row in shares), \
        [(row["closeShown"], row["controlsShown"]) for row in shares][:1]
    assert 0 < shares[1]["shareOpacity"] < 1 and shares[-1]["shareOpacity"] == 1, "the pop-up fades in"
    shown = [row for row in shares if row["shareOpacity"] == 1 and not row["closePressed"]]
    pressed = [row for row in shares if row["closePressed"]]
    assert len(shown) >= parts["shareShow"] * fps - 1, f"the share card shows {len(shown) / fps:.2f} s"
    assert pressed and shares.index(pressed[0]) + len(pressed) == len(shares), "X is pressed last"
    assert all(not row["shareOpen"] and row["recapShown"] and row["recapOpacity"] == 1 and not row["controlsShown"]
               for row in cards_page), cards_page[:1]
    after = evidence[evidence.index(cards_page[-1]) + 1:]
    assert len(after) <= 1 and all(not row["shareOpen"] for row in after), "the film ends on the card page"
    assert not any(row["endcard"] for row in evidence), "no end card in the video"


def check_part_frames(video, evidence):
    """The encoded frames show each part: the replay, the map, the pack and the end card
    look different from one another."""
    def frame_at(seconds, name):
        path = video.with_suffix(f".{name}.png")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(video),
                        "-frames:v", "1", str(path)], check=True)
        return path

    def psnr(a, b):
        result = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(a), "-i", str(b), "-lavfi", "psnr",
                                 "-f", "null", "-"], capture_output=True, text=True, check=True)
        match = re.search(r"average:([\d.]+|inf)", result.stderr)
        return float("inf") if match[1] == "inf" else float(match[1])

    maps = [row for row in evidence if row["layer"] == "map"]
    packs = [row for row in evidence if row["layer"] == "story"]
    replay = [row for row in evidence if row["layer"] == "shell" and row["beforeRecap"]]
    shots = {"replay": replay[-1]["time"] - .2}
    if maps:
        shots["map"] = maps[-1]["time"] - .1
    shots["pack"] = packs[-1]["time"] - .1
    shots["share"] = [row for row in evidence if row["part"] == "share"][30]["time"]
    shots["card"] = evidence[-1]["time"] - .05
    paths = {name: frame_at(at, f"part-{name}") for name, at in shots.items()}
    names = list(paths)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert psnr(paths[a], paths[b]) < 30, f"{a} and {b} frames look the same"


def check_map_frame(video, evidence):
    """The encoded finished map shows the whole tree where the layout puts it: You and every
    node are inside the frame and drawn at their place (a Clay or Black ring on the
    Natural ground).
    On a Retina screen the map came out zoomed in, You at the right edge."""
    done = [row for row in evidence if row["layer"] == "map" and row.get("mapAt")]
    row = done[len(done) // 2]
    frame = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{row['time']:.3f}", "-i", str(video), "-frames:v", "1",
                            "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    assert len(frame) == 1920 * 1080
    def ring(x, y, r):
        # The darkest pixel on the node's ring, against the light ground at its centre gap.
        best = 255
        for k in range(48):
            a = k * math.pi / 24
            for d in (r - 2, r - 1, r):
                px, py = round(x + d * math.cos(a)), round(y + d * math.sin(a))
                if 0 <= px < 1920 and 0 <= py < 1080:
                    best = min(best, frame[py * 1920 + px])
        return best
    you = row["mapYou"]
    assert abs(you["x"] - 960) < 1, you
    nodes = row["mapAt"] + [you]
    assert all(n["r"] <= n["x"] <= 1920 - n["r"] and n["r"] <= n["y"] <= 1080 - n["r"] for n in nodes), nodes
    lit = [ring(n["x"], n["y"], n["r"]) for n in nodes]
    # Node rings are Clay (about 210 in grey) or Black (about 20, rank 1 and You) on the
    # Natural ground (about 237).
    assert max(lit) < 228, f"a map node is not where the layout puts it: {lit}"
    assert min(lit) < 120, f"the rank 1 node and You have Black rings: {lit}"
    ground = frame[40 * 1920 + 1880]
    assert ground > 228, ground


def check_cover(browser, source, video):
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    page.add_init_script("window.REWIND_EXPORT=true")
    page.goto(source.as_uri())
    page.add_style_tag(content="*{animation:none!important;transition:none!important}")
    page.evaluate("document.fonts.ready")
    reference = video.with_suffix(".reference.png")
    page.screenshot(path=str(reference))
    page.close()
    cover = video.with_suffix(".cover.png")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video),
                    "-frames:v", "1", str(cover)], check=True)
    result = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(reference),
                             "-i", str(cover), "-lavfi", "psnr", "-f", "null", "-"],
                            capture_output=True, text=True, check=True)
    match = re.search(r"average:([\d.]+|inf)", result.stderr)
    assert match and float(match[1]) > 38, result.stderr
    print("Encoded opening matches the actual browser layout", flush=True)


def check_unsupported(browser, source):
    page = browser.new_page()
    page.add_init_script("window.VideoEncoder=undefined")
    page.goto(source.as_uri() + "#recap")
    open_share(page)
    page.locator("#download-video").click()
    assert "This browser cannot create video" in page.locator("#video-status").inner_text()
    assert page.locator("iframe").count() == 0
    assert page.locator("#cancel-video").is_hidden()
    page.locator("#close-share").click()
    assert not page.locator("#share-dialog").evaluate("d=>d.open")
    page.locator("#again").click()
    assert page.evaluate("window.rewindPlayback().playing")
    page.close()
    print("Unsupported browser keeps the replay usable and explains the next step", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path)
    args = parser.parse_args()
    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        parser.error("ffmpeg and ffprobe are required for video verification")
    source = ROOT / "out/browser-video-fixture.html"
    small = ROOT / "out/browser-video-small.html"
    fixture(source)
    fixture(small, message=False)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **launch_options(args.chrome))
        check_unsupported(browser, source)
        video = ROOT / "out/browser-video-verified.mp4"
        check_video(browser, source, video)
        check_cover(browser, source, video)
        check_video(browser, small, ROOT / "out/browser-video-fallback.webm", webm=True)
        # A Retina screen in a short window makes the same film; the map fits.
        check_video(browser, source, ROOT / "out/browser-video-retina.mp4", dpr=2, size=(1280, 560), again=False)
        browser.close()


if __name__ == "__main__":
    main()
