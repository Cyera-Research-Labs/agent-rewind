#!/usr/bin/env python3
"""Build a local level, badge and personality gallery with real finale previews.

Everything here is invented example activity. The gallery reads web/profile.js
directly (levels, rules, personas, paint and paintEmblem), so it never keeps a
second copy of the artwork or the names.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import rewind


def examples():
    start = datetime(2026, 8, 1, tzinfo=timezone.utc).timestamp()

    def session(identity, day, hours=(10,), model="claude-sonnet"):
        events = [{"at": start + day * 86400 + hour * 3600, "kind": "usage", "model": model,
                   "input": 5000, "output": 1200, "cacheRead": 4000} for hour in hours]
        return {"id": identity, "harness": "claude", "start": events[0]["at"],
                "end": events[-1]["at"], "events": events}

    voyager = [session(f"v{i}", i, (10, 11)) for i in range(24)]
    records = {
        "uncharted": [session("f", 0)],
        "stargazer": [session(f"s{i}", day) for i, day in enumerate((0, 7, 15, 29))],
        "orbiter": [session(f"o{i}", i * 4) for i in range(8)],
        "voyager": voyager,
        "scout": [session(f"s{i}", i, (10, 11), f"example-model-{i % 6 + 1}")
                  for i in range(30)],
        "missionControl": voyager,
        "nightWatch": [session(f"n{i}", i * 2, (19, 20, 21)) for i in range(12)],
        "comet": [session(f"c{i}", 0, (10 + i / 60,)) for i in range(20)]
                 + [session("later", 29)],
    }
    output = {}
    for key, sessions in records.items():
        links = ([{"from": "v0", "to": f"v{i}", "at": start + i * 86400 + 36000}
                  for i in range(1, 7)] if key == "missionControl" else [])
        data = rewind.finish(sessions, links, {}, True)
        data["timeZone"] = "Asia/Jerusalem"
        output[key] = data
    # A realistic combined finale also exercises the two-badge layout.
    combined = rewind.finish(records["scout"], [
        {"from": "s0", "to": f"s{i}", "at": start + i * 86400 + 36000} for i in range(1, 7)
    ], {}, True)
    combined["timeZone"] = "Asia/Jerusalem"
    output["combined"] = combined
    # A busy month with a concentrated burst, model variety, late hours and
    # explicit sends qualifies for every badge without overriding the rules.
    all_sessions = [
        session(f"all-{i}", i, (19, 20, 21, 22), f"example-model-{i % 6 + 1}")
        for i in range(30)
    ] + [session(f"burst-{i}", 0, (19 + i / 120,)) for i in range(40)]
    all_links = [{"from": "all-0", "to": f"all-{i}", "at": start + i * 86400 + 19 * 3600}
                 for i in range(1, 7)]
    all_sessions[0]["events"].extend({"at": link["at"], "kind": "activity"} for link in all_links)
    all_sessions[0]["end"] = all_links[-1]["at"]
    all_badges = rewind.finish(all_sessions, all_links, {}, True)
    all_badges["timeZone"] = "Asia/Jerusalem"
    output["allBadges"] = all_badges
    # Every personality, on the demo story (design QA only).
    for persona in rewind.PERSONAS:
        output[f"persona-{persona}"] = rewind.demo_data(persona)
    return output


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Rewind profile review</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#160923;color:#fbfbfb;font:18px/1.5 "Helvetica Neue",Arial,sans-serif}
main{max-width:1480px;margin:auto;padding:44px 32px 64px}h1{font:500 48px/1.1 "Helvetica Neue",Arial,sans-serif;margin:12px 0}
p{color:#e8c6ff;margin:0 0 24px}.eyebrow{color:#d28eff;font-size:14px}
.gallery{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:24px 0 44px}
#persona-gallery{grid-template-columns:repeat(4,minmax(0,1fr))}
button,a{font:inherit;color:inherit}button{cursor:pointer;border:1px solid #d28eff40;background:#441363;border-radius:16px}
button:focus-visible,a:focus-visible{outline:2px solid #d28eff;outline-offset:4px}
.character{padding:16px;display:flex;flex-direction:column;align-items:center;gap:6px;text-align:center}
button.character:hover,.character[aria-pressed=true]{border-color:#d28eff}
.character canvas{width:168px;height:168px;max-width:100%;image-rendering:pixelated}
.character img{display:block;width:168px;height:120px;max-width:100%;object-fit:cover;border-radius:12px;background:#441363}
.character strong{font-weight:500;font-size:22px}
.character .priority{font-size:15px;color:#d28eff}
.character .criteria{font-size:16px;color:#f6e8ff}
h2{font:500 32px/1.2 "Helvetica Neue",Arial,sans-serif;margin:0 0 12px}
.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.toolbar button{padding:9px 16px}.toolbar button[aria-pressed=true]{background:#d28eff;color:#160923}
.viewport{display:flex;justify-content:center;background:#160923;overflow:auto;border:1px solid #d28eff40}
iframe{display:block;border:0;width:100%;height:960px;flex:none}
#open-example{color:#d28eff;margin-left:auto}#example-label{margin:0 0 16px}
@media(max-width:900px){main{padding:28px 16px}.gallery,#persona-gallery{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
 h1{font-size:36px}#open-example{margin-left:0}}
@media(max-width:520px){.gallery,#persona-gallery{grid-template-columns:1fr}}
</style></head><body><main>
<span class="eyebrow">Design preview, invented activity</span>
<h1>Levels, badges and personalities</h1>
<p>Names, rules and pictures come straight from profile.js. Select one to see it in a finale.</p>
<section aria-labelledby="level-heading">
<h2 id="level-heading">Levels</h2>
<p>One unit: active days in up to 30 days, ending at the latest record.</p>
<div class="gallery" id="level-gallery"></div>
</section>
<section aria-labelledby="badge-heading">
<h2 id="badge-heading">Badges</h2>
<p>Every earned badge is shown, in this order.</p>
<div class="gallery" id="badge-gallery"></div>
</section>
<section aria-labelledby="persona-heading">
<h2 id="persona-heading">Personalities</h2>
<p>Everyone gets exactly one. Rules are checked in this order. These previews force the persona on the demo story.</p>
<div class="gallery" id="persona-gallery"></div>
</section>
<h2>In the replay</h2>
<p id="example-label">Voyager with all four badges</p>
<div class="toolbar">
<button id="combined" type="button">All-badge example</button>
<button id="desktop" type="button" aria-pressed="true">Desktop</button>
<button id="phone" type="button" aria-pressed="false">Phone</button>
<a id="open-example" href="example-allBadges.html#recap" target="_blank">Open full replay</a>
</div>
<div class="viewport"><iframe id="example" title="Example finale preview" src="example-allBadges.html#recap"></iframe></div>
</main><script>/* PROFILE */</script><script>const PHOTOS=/* PHOTOS */;
const P=RewindProfile,frame=document.getElementById('example'),cards=[];
function select(key,label){
 frame.src='example-'+key+'.html#recap';
 document.getElementById('open-example').href=frame.src;
 document.getElementById('example-label').textContent=label;
 for(const card of cards)card.setAttribute('aria-pressed',String(card.dataset.key===key));
}
function add(list,{id,key,title,priority,criteria,art}){
 const button=document.createElement('button');button.type='button';button.className='character';
 button.dataset.id=id;button.dataset.key=key;button.setAttribute('aria-pressed','false');
 const portrait=document.createElement(art==='photo'?'img':'canvas');portrait.setAttribute('aria-hidden','true');
 if(art==='photo'){portrait.alt='';if(PHOTOS[P.photos[id]])portrait.src=PHOTOS[P.photos[id]];}else art(portrait);
 const name=document.createElement('strong');name.textContent=title;
 const order=document.createElement('span');order.className='priority';order.textContent=priority;
 const rule=document.createElement('span');rule.className='criteria';rule.textContent=criteria;
 button.append(portrait,name,order,rule);button.onclick=()=>select(key,title+' in the finale');
 document.getElementById(list).append(button);cards.push(button);
}
P.levels.forEach((l,i)=>add('level-gallery',{id:l.id,key:l.id,title:l.title,
 priority:`Level ${i+1} of ${P.levels.length}`,criteria:l.rule,art:c=>P.paint(c,l.id)}));
P.rules.forEach((r,i)=>add('badge-gallery',{id:r.id,key:r.id,title:r.title,
 priority:`Badge order ${i+1} of ${P.rules.length}`,criteria:r.text,art:c=>P.paint(c,r.id)}));
// Each persona is shown as its photo.
P.personas.forEach((p,i)=>add('persona-gallery',{id:p.id,key:'persona-'+p.id,title:p.name,
 priority:`Rule ${i+1} of ${P.personas.length}`,criteria:p.rule,art:'photo'}));
add('persona-gallery',{id:'original',key:'persona-original',title:P.original.name,priority:'Fallback',
 criteria:P.original.rule,art:'photo'});
document.getElementById('combined').onclick=()=>select('allBadges','Voyager with all four badges');
for(const id of ['desktop','phone'])document.getElementById(id).onclick=()=>{
 frame.style.width=id==='phone'?'min(390px,100%)':'100%';
 frame.style.height=id==='phone'?'844px':'960px';
 for(const choice of ['desktop','phone'])document.getElementById(choice).setAttribute('aria-pressed',String(id===choice));
};
</script></body></html>"""


def build(output, fonts=False):
    """Write the gallery and its example replays. fonts=True embeds the licensed brand
    fonts when they are present locally; those pages then must not be shared."""
    output.mkdir(parents=True, exist_ok=True)
    for key, data in examples().items():
        rewind.write_html(data, output / f"example-{key}.html", fonts=fonts)
    script = (ROOT / "web/profile.js").read_text(encoding="utf-8")
    page = output / "index.html"
    page.write_text(PAGE.replace("/* PROFILE */", script).replace("/* PHOTOS */", rewind.persona_photos()),
                    encoding="utf-8")
    return page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "out/profile-preview")
    parser.add_argument("--fonts", action="store_true",
                        help="embed the licensed brand fonts if present (local review only, never share)")
    args = parser.parse_args()
    print(build(args.output.resolve(), fonts=args.fonts))
