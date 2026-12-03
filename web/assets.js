/* Assets: what each picture in the replay means. Static explanation only; it
   reads no history data. Opens from the header and from About. No network IO.
   Each kind of picture has its own small motion (CSS, off with reduced motion). */
"use strict";
const RewindAssets = (() => {
  const LILAC = "#d28eff", HAZE = "#56544e", OFFWHITE = "#160923", BLACK = "#fbfbfb", MUTED = "#d4d2c8";
  // The same brand-only model tints as the replay, biggest model first.
  // The same six model tints as replay.js TINTS (Lilac, Purples/2, Black, Stone, Deep Purple, Ash).
  const TINTS = [LILAC, "#6d2d93", "#160923", "#787771", "#441363", "#56544e"];
  let built = false;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const logoPath = (harness, x, y, scale) => {
    const icon = RewindLogos.harnessIcon(harness);
    if (icon.type === "text")
      return `<text x="${x + 12 * scale}" y="${y + 16 * scale}" fill="${OFFWHITE}" font-size="${15 * scale / .9}" font-weight="600" text-anchor="middle">${icon.text}</text>`;
    return `<path transform="translate(${x} ${y}) scale(${scale})" d="${icon.d}" ${icon.type === "fill" ?
      `fill="${OFFWHITE}"` : `fill="none" stroke="${OFFWHITE}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"`}/>`;
  };
  // A logo badge as SVG: Black disc, tinted ring and the real logo in Offwhite.
  function badge(harness, {tint = LILAC, r = 24, cls = "bob"} = {}) {
    const size = 88, c = size / 2, s = r * 1.08;
    return `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true"><g class="${cls}">`
      + `<circle cx="${c}" cy="${c}" r="${r}" fill="${BLACK}" stroke="${tint}" stroke-width="2"/>`
      + logoPath(harness, c - s / 2, c - s / 2, s / 24) + "</g></svg>";
  }
  // Eight dots on a ring that step around, the same motion as the replay's rings.
  const stepRing = (cx, cy, R, dot, color) => Array.from({length: 8}, (_, k) =>
    `<g transform="rotate(${k * 45} ${cx} ${cy})"><circle class="step-dot" style="--k:${k}" cx="${cx}" cy="${cy - R}" r="${dot}" fill="${color}"/></g>`).join("");
  function youSvg() {
    const paths = [...document.querySelectorAll(".brand svg g path")].map(p => `<path d="${p.getAttribute("d")}"/>`).join("");
    return `<svg viewBox="0 0 88 88" width="88" height="88" aria-hidden="true">${stepRing(44, 44, 36, 2.2, LILAC)}`
      + `<circle cx="44" cy="44" r="24" fill="${BLACK}" stroke="${HAZE}" stroke-width="2"/>`
      + `<g transform="translate(33.5 33.5) scale(.65)" fill="${OFFWHITE}">${paths}</g></svg>`;
  }
  function cloudSvg() {
    const dots = [];
    for (let i = 0; i < 28; i++) {
      const a = i * 2.4, d = 26 + (i % 3) * 5;
      dots.push(`<circle class="gather" style="--i:${i}" cx="${(60 + Math.cos(a) * d * 1.35).toFixed(1)}" cy="${(44 + Math.sin(a) * d * .8).toFixed(1)}" r="${i % 4 ? 1.6 : 2.4}" fill="${i % 3 ? LILAC : HAZE}"/>`);
    }
    return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true">${dots.join("")}`
      + `<circle cx="60" cy="44" r="15" fill="${BLACK}" stroke="${LILAC}" stroke-width="2"/>`
      + logoPath("claude", 51.5, 35.5, .71) + `<rect class="count-pill" x="78" y="66" width="38" height="16" rx="8" fill="#eeede7" stroke="${LILAC}"/>`
      + `<text x="97" y="78" fill="${OFFWHITE}" font-size="10" text-anchor="middle">+28</text></svg>`;
  }
  function subSvg() {
    return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true"><path class="draw" d="M44 44L88 30" stroke="${HAZE}" stroke-width="1.2" pathLength="100"/>`
      + `<circle cx="44" cy="44" r="18" fill="${BLACK}" stroke="${LILAC}" stroke-width="2"/>`
      + logoPath("claude", 34, 34, .83)
      + `<g class="split"><circle cx="88" cy="30" r="10" fill="${BLACK}" stroke="${LILAC}" stroke-width="1.5"/>`
      + logoPath("claude", 82.5, 24.5, .46) + `</g></svg>`;
  }
  // Lines, each as a small drawing: what is joined, and how it moves.
  function lineSvg(kind) {
    const a = {x: 18, y: 58}, b = {x: 102, y: 58};
    const node = (p, r, stroke) => `<circle cx="${p.x}" cy="${p.y}" r="${r}" fill="${BLACK}" stroke="${stroke}" stroke-width="1.75"/>`;
    if (kind === "you")
      return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true"><path class="draw" d="M${a.x} ${a.y}L${b.x} ${b.y - 24}" stroke="${LILAC}" stroke-width="2" stroke-opacity=".7" pathLength="100"/>`
        + node(a, 9, HAZE) + `<circle cx="${a.x}" cy="${a.y}" r="3.5" fill="${OFFWHITE}"/>` + node({x: b.x, y: b.y - 24}, 9, LILAC) + "</svg>";
    if (kind === "map")
      return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true" fill="none" stroke-linecap="round">`
        + `<path class="draw" d="M60 4V16C60 22 52 22 52 30V36Q52 44 44 44H32M60 16C60 22 68 22 68 30V58Q68 66 76 66H88M60 16V70Q60 78 52 78H40" stroke="${LILAC}" stroke-width="1.75" pathLength="100"/>`
        + `<circle cx="26" cy="44" r="6" fill="${BLACK}" stroke="${LILAC}" stroke-width="1.5"/>`
        + `<circle cx="94" cy="66" r="6" fill="${BLACK}" stroke="${LILAC}" stroke-width="1.5"/>`
        + `<circle cx="34" cy="78" r="6" fill="${BLACK}" stroke="${LILAC}" stroke-width="1.5"/></svg>`;
    if (kind === "helper")
      return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true"><path class="draw" d="M30 50L92 34" stroke="${HAZE}" stroke-width="1" pathLength="100"/>`
        + node({x: 30, y: 50}, 11, LILAC) + `<g class="split">${node({x: 92, y: 34}, 7, LILAC)}</g></svg>`;
    return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true"><path d="M${a.x} ${a.y}Q60 8 ${b.x} ${b.y}" fill="none" stroke="${OFFWHITE}" stroke-width="1.75" stroke-dasharray="5 4"/>`
      + node(a, 9, LILAC) + node(b, 9, LILAC) + `<circle class="packet" cx="${a.x}" cy="${a.y}" r="3.5" fill="${OFFWHITE}"/></svg>`;
  }
  function card(art, title, text, extra, motion) {
    const item = el("li", "asset" + (motion ? ` ${motion}` : ""));
    item.tabIndex = 0;
    if (art) {
      const box = el("div", "asset-art");
      if (typeof art === "string") box.innerHTML = art; else box.append(art);
      item.append(box);
    }
    const head = el("strong");
    if (title && typeof title === "object") head.append(title); else head.textContent = title;
    item.append(head);
    if (text) item.append(el("p", "", text));
    if (extra) item.append(extra);
    return item;
  }
  function section(dialog, title, items, wide, lead) {
    const part = el("section", "assets-section");
    // A stable name, so a link elsewhere can open Assets on this section.
    part.dataset.section = title.toLowerCase().split(",")[0].replace(/[^a-z]+/g, "-").replace(/^-|-$/g, "");
    part.append(el("h3", "", title));
    if (lead) part.append(el("p", "assets-section-lead", lead));
    const list = el("ul", wide === "compact" ? "asset-grid compact" : wide ? "asset-grid wide" : "asset-grid");
    items.forEach((item, i) => { item.style.setProperty("--n", i); list.append(item); });
    part.append(list);
    dialog.append(part);
  }
  const headWithIcon = (icon, text) => {
    const head = el("span");
    head.innerHTML = RewindLogos.svg(icon, "access-logo");
    head.append(text);
    return head;
  };
  // Export labels mapped to logo keys, as in the replay.
  const ICON_KEY = {"Other tools": "Other MCP tools", "Other connectors": "Other MCP tools", "Browser control": "Browser",
    "Git remotes": "Git", "Local Git": "Git"};
  const icon = name => RewindLogos.accessIcon(ICON_KEY[name] || name);
  function build(dialog) {
    const close = el("button", "quiet close icon-button");
    close.type = "button"; close.setAttribute("aria-label", "Close assets");
    close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    close.onclick = () => dialog.close();

    const title = el("h2"); title.id = "assets-title"; title.innerHTML = "What each picture <em>means</em>";
    dialog.append(close, title, el("p", "assets-lead", "One line for each thing you see in the replay and the summary."));

    const harnesses = ["claude", "codex", "cursor", "gemini", "copilot", "opencode", "pi"];
    section(dialog, "Coding agents", harnesses.map((h, i) => card(badge(h, {tint: TINTS[i % TINTS.length]}),
      RewindLogos.harnessName(h), "", null, "m-bob")), "compact", "Each agent is its real logo in a circle. Each kind gets its own ring around you.");

    const tints = el("span", "tint-row");
    TINTS.forEach((t, i) => { const dot = el("i"); dot.style.background = t; dot.style.setProperty("--i", i); tints.append(dot); });
    section(dialog, "In the replay", [
      card(youSvg(), "You", "You sit in the middle. Every agent you start links back to you.", null, "m-step"),
      card(subSvg(), "Sub-agent", "A smaller round logo: an agent started by another agent to do part of the work.", null, "m-split"),
      card(cloudSvg(), "Sub-agent cloud and +N pill", "Many sub-agents from one agent gather as dots. The pill counts them.", null, "m-gather"),
      card(tints, "Ring color", "The model with the most AI tokens in that session.", null, "m-tints"),
      card(badge("claude", {tint: MUTED, cls: "breathe"}), "Muted ring", "Only timing was recorded, so the model is unknown.", null, "m-breathe")
    ]);

    section(dialog, "Lines", [
      card(lineSvg("you"), "Solid line to you", "An agent you started.", null, "m-draw"),
      card(lineSvg("helper"), "Thin line between logos", "A sub-agent and the agent that started it.", null, "m-draw"),
      card(lineSvg("message"), "Agent-to-agent send", "One agent asked to send a message to another (A2A). A send does not prove it arrived.", null, "m-packet"),
      card(lineSvg("map"), "Access map lines", "After the replay: one line from you for each system your agents reached. The most used hangs lowest, in the middle, on the thickest line.", null, "m-draw")
    ]);

    // Login types: how agents got in (shown on each system, not as a second list).
    const userIcon = {type: "stroke", d: "M12 3.5a4 4 0 1 0 0 8a4 4 0 1 0 0-8z M4.5 20.5c1-4 4-6.5 7.5-6.5s6.5 2.5 7.5 6.5"};
    const keyIcon = {type: "stroke", d: "M8 3.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 1 0 0-9z M11.2 11.2L20.5 20.5 M15.5 15.5l2.5-2.5 M18 18l2-2"};
    section(dialog, "Login types", [
      card("", headWithIcon(userIcon, "Your user account"), "The agent runs as you on this computer. Shell, files and Docker need no extra login.", null, "m-pop"),
      card("", headWithIcon(keyIcon, "Command-line login"), "Git credentials for git push, a GitHub CLI token, SSH keys, or the login of a tool like aws.", null, "m-pop"),
      card("", headWithIcon(icon("Gmail"), "Connector login"), "A connector login, like Gmail or Slack, shown with its product mark.", null, "m-pop"),
      card("", headWithIcon(icon("Other connectors"), "Other Claude connectors"), "Connectors you added in Claude. Rewind cannot read their names.", null, "m-pop")
    ], true, "How your agents got in. Rewind infers it from tool and program names and never sees the key.");

    const channel = text => el("span", "channel-tag", text);
    section(dialog, "How agents reached things", [
      card("", channel("Connector"), "Through a connector like Slack or Gmail.", null, "m-tag"),
      card("", channel("CLI"), "Through a program like gh, aws or kubectl.", null, "m-tag"),
      card("", channel("Local"), "The shell, files and other agents on this computer.", null, "m-tag"),
      card("", channel("Web"), "Public web pages. No login needed.", null, "m-tag")
    ], true, "Each system shows how agents reached it. Only systems outside this computer count as systems.");

    const systemCard = (name, shown, text) => card("", headWithIcon(icon(name), shown || name), text, null, "m-pop");
    const named = ["Git remotes", "GitHub", "GitLab", "Slack", "Notion", "Jira", "Confluence", "Linear", "Google Workspace",
      "Snowflake", "Salesforce", "Figma", "Zoom", "Asana", "Gmail", "Google Drive", "Google Calendar", "Google Sheets", "Google Docs",
      "Google Slides", "HiBob", "HubSpot", "Atlassian", "AWS", "Google Cloud", "Azure", "Kubernetes", "Terraform"];
    section(dialog, "Systems", [
      systemCard("Remote hosts", "", "Another computer, through ssh, scp or rsync."),
      systemCard("Browser control", "", "The sites your browser opens when an agent drives it with a browser tool."),
      systemCard("Other connectors", "Other Claude connectors", "Connectors you added in Claude. Rewind cannot tell which product they are."),
      ...named.map(n => systemCard(n, "", n === "Git remotes" ? "Only git push. Pull, fetch and clone are Local Git." : ""))
    ], false, "Places outside this computer. Only these count toward your number of systems. All unnamed connectors count as one, and so do all other computers.");
    section(dialog, "This computer, the web and other agents", [
      systemCard("Shell", "", "Commands in a terminal."),
      systemCard("Files", "", "Reading and editing files."),
      systemCard("Docker", "", "Containers on this computer."),
      systemCard("Local Git", "", "Git on this computer, including pull, fetch and clone."),
      systemCard("Databases", "", "A local database client, for example psql or mysql."),
      systemCard("Agents", "Other agents", "Starting or messaging other agents."),
      systemCard("Other tools", "", "A local tool with no known logo."),
      systemCard("Web", "", "Public web pages.")
    ], false, "Shown in the list, never counted as systems.");

    const storageArt = () => {
      const colors = [LILAC, HAZE, "#d4d2c8"], widths = [62, 26, 12];
      return `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true">${widths.map((w, i) =>
        `<rect class="grow" style="--i:${i}" x="${10 + widths.slice(0, i).reduce((a, b) => a + b, 0)}" y="38" width="${w - 2}" height="12" rx="${i ? 0 : 6}" fill="${colors[i]}"/>`).join("")}</svg>`;
    };
    const tidyArt = `<svg viewBox="0 0 120 88" width="120" height="88" aria-hidden="true" fill="none" stroke="${LILAC}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">`
      + `<g class="lid"><path d="M44 30h32M52 30v-5h16v5"/></g><path d="M48 30l3 34h18l3-34M56 40v15M64 40v15"/></svg>`;
    section(dialog, "On your summary", [
      card(storageArt(), "Storage list", "How much agent history each tool keeps on this computer.", null, "m-grow"),
      card(tidyArt, "Tidy-up prompt", "A prompt you copy into your agent. Only items you approve go to the Trash.", null, "m-lid")
    ]);

    const portrait = id => { const c = el("canvas", `asset-portrait p-${id}`); c.setAttribute("aria-hidden", "true"); RewindProfile.paint(c, id); return c; };
    const sentence = text => text.charAt(0).toUpperCase() + text.slice(1);
    section(dialog, "Levels", RewindProfile.levels.map(l => card(portrait(l.id), l.title, sentence(l.rule), null, `m-level-${l.id}`)), false,
      "Levels look at up to the last 30 days of your own history.");
    const badgeLines = {missionControl: "5 or more messages between agents, across 2 days.",
      scout: "6 or more models, each used on 3 or more days.",
      nightWatch: "60% or more of active hours between 10 pm and 6 am. Needs your time zone.",
      comet: "20 or more agents and sub-agents started within one hour."};
    section(dialog, "Badges, shown in this order", RewindProfile.rules.map(r => card(portrait(r.id), r.title, badgeLines[r.id] || r.text, null, `m-badge-${r.id}`)), false,
      "Short versions. The exact rules are in About.");

    // Short versions; About lists each exact rule. Each persona is its photo (the
    // pixel-art emblems are retired), embedded by rewind.py as data.
    const personaLines = {conductor: "20 or more sub-agents, 40% or more of all agents and sub-agents.",
      switchboard: "5 or more systems outside this computer, and 100 or more tool actions that reach one.", prism: "4 or more models, none with more than 70% of AI tokens.",
      "night-owl": "60% or more of active hours between 10 pm and 6 am. Needs your time zone.", supernova: "20 or more agents started, 40% or more on one day, over 5 or more active days.",
      pulsar: "Active on half or more of the days, over 28 days or more.", loyalist: "One coding agent runs 90% or more of your agents and sub-agents.",
      original: "None of the other seven rules fit."};
    let photos = {};
    try { photos = JSON.parse(document.getElementById("persona-photos").textContent) || {}; } catch { photos = {}; }
    section(dialog, "Personalities", [...RewindProfile.personas, RewindProfile.original].map(p => {
      const img = el("img", "persona-photo asset-photo"); img.alt = ""; img.setAttribute("aria-hidden", "true");
      const src = photos[RewindProfile.photos[p.id]];
      if (typeof src === "string" && src.startsWith("data:image/")) img.src = src; else img.classList.add("no-photo");
      const item = card(img, p.name, p.tagline);
      item.append(el("p", "asset-rule", personaLines[p.id] || p.rule));
      return item;
    }), false, "You get exactly one. Rules are checked in a fixed order. Short versions here, exact rules in About.");

  }
  // open("levels") opens Assets on the Levels section, with the badges
  // right below it; open() opens it at the top.
  function open(target) {
    const dialog = document.getElementById("assets");
    if (!dialog) return;
    if (!built) { build(dialog); built = true; }
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
    const part = target && dialog.querySelector(`.assets-section[data-section="${target}"]`);
    if (part) {
      const head = part.querySelector("h3");
      dialog.scrollTop = Math.max(0, part.offsetTop - 24);
      head.tabIndex = -1; head.focus({preventScroll: true});
    }
  }
  return {open};
})();
if (typeof window !== "undefined") window.RewindAssets = RewindAssets;
