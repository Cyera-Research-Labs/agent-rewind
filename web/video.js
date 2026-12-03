/* Local video export. The same replay renders in an isolated 1080p frame: the replay,
   then the access map and the pack, then the share pop-up, its close, and the card page.
   Each part's length comes from rewindVideoParts(). */
"use strict";

// One H.264 video track, with constant frame duration and no reordered frames.
// WebCodecs supplies length-prefixed AVC samples and the decoder configuration.
function rewindMP4(samples, description, width, height, fps) {
  const bytes = (...values) => new Uint8Array(values);
  const text = value => new TextEncoder().encode(value);
  const join = parts => {
    const result = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let offset = 0;
    for (const part of parts) { result.set(part, offset); offset += part.length; }
    return result;
  };
  const u32 = (...values) => {
    const buffer = new Uint8Array(values.length * 4), view = new DataView(buffer.buffer);
    values.forEach((value, i) => view.setUint32(i * 4, value));
    return buffer;
  };
  const u16 = (...values) => {
    const buffer = new Uint8Array(values.length * 2), view = new DataView(buffer.buffer);
    values.forEach((value, i) => view.setUint16(i * 2, value));
    return buffer;
  };
  const box = (type, ...parts) => join([u32(8 + parts.reduce((n, p) => n + p.length, 0)), text(type), ...parts]);
  const full = (type, flags, ...parts) => box(type, u32(flags), ...parts);
  const matrix = u32(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000);
  const timescale = fps * 1000, duration = samples.length * 1000;
  const ftyp = box("ftyp", text("isom"), u32(512), text("isomiso2avc1mp41"));
  const mdat = box("mdat", ...samples.map(sample => sample.bytes));
  const avc1 = box("avc1", new Uint8Array(6), u16(1), new Uint8Array(16),
    u16(width, height), u32(0x480000, 0x480000, 0), u16(1),
    new Uint8Array(32), u16(24, 0xffff), box("avcC", description));
  const stbl = box("stbl",
    full("stsd", 0, u32(1), avc1),
    full("stts", 0, u32(1, samples.length, 1000)),
    full("stss", 0, u32(samples.filter(s => s.key).length),
      u32(...samples.flatMap((s, i) => s.key ? [i + 1] : []))),
    full("stsc", 0, u32(1, 1, samples.length, 1)),
    full("stsz", 0, u32(0, samples.length), u32(...samples.map(s => s.bytes.length))),
    full("stco", 0, u32(1, ftyp.length + 8)));
  const minf = box("minf", full("vmhd", 1, u16(0, 0, 0, 0)),
    box("dinf", full("dref", 0, u32(1), full("url ", 1))), stbl);
  const mdia = box("mdia", full("mdhd", 0, u32(0, 0, timescale, duration), u16(0x55c4, 0)),
    full("hdlr", 0, u32(0), text("vide"), new Uint8Array(12), text("Video\0")), minf);
  const trak = box("trak", full("tkhd", 7, u32(0, 0, 1, 0, duration), new Uint8Array(8),
    u16(0, 0, 0, 0), matrix, u32(width * 65536, height * 65536)), mdia);
  const moov = box("moov", full("mvhd", 0, u32(0, 0, timescale, duration, 0x10000),
    u16(0x100, 0), new Uint8Array(8), matrix, new Uint8Array(24), u32(2)), trak);
  return new Blob([ftyp, mdat, moov], {type: "video/mp4"});
}

// A local WebM fallback for browsers with VP9 encoding but no H.264 encoder.
function rewindWebM(samples, width, height, fps) {
  const join = parts => {
    const result = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let offset = 0;
    for (const part of parts) { result.set(part, offset); offset += part.length; }
    return result;
  };
  const uint = value => {
    const parts = [];
    do { parts.unshift(value % 256); value = Math.floor(value / 256); } while (value);
    return new Uint8Array(parts);
  };
  const size = value => {
    let length = 1;
    while (value >= 2 ** (length * 7) - 1) length++;
    const bytes = new Uint8Array(length);
    for (let i = length - 1; i >= 0; i--) { bytes[i] = value % 256; value = Math.floor(value / 256); }
    bytes[0] |= 1 << (8 - length);
    return bytes;
  };
  const element = (id, ...parts) => {
    const data = join(parts);
    return join([uint(id), size(data.length), data]);
  };
  const number = (id, value) => element(id, uint(value));
  const text = (id, value) => element(id, new TextEncoder().encode(value));
  const duration = new Uint8Array(8);
  new DataView(duration.buffer).setFloat64(0, samples.length * 1000 / fps);
  const header = element(0x1a45dfa3, number(0x4286, 1), number(0x42f7, 1),
    number(0x42f2, 4), number(0x42f3, 8), text(0x4282, "webm"),
    number(0x4287, 4), number(0x4285, 2));
  const info = element(0x1549a966, number(0x2ad7b1, 1000000), element(0x4489, duration),
    text(0x4d80, "Agent Rewind"), text(0x5741, "Agent Rewind"));
  const tracks = element(0x1654ae6b, element(0xae, number(0xd7, 1), number(0x73c5, 1),
    number(0x83, 1), number(0x9c, 0), text(0x86, "V_VP9"),
    number(0x23e383, Math.round(1000000000 / fps)),
    element(0xe0, number(0xb0, width), number(0xba, height))));
  const clusters = [];
  let blocks = [], origin = 0;
  for (const sample of samples) {
    const at = Math.round(sample.timestamp / 1000);
    if (!blocks.length || sample.key || at - origin > 30000) {
      if (blocks.length) clusters.push(element(0x1f43b675, number(0xe7, origin), ...blocks));
      blocks = []; origin = at;
    }
    const block = new Uint8Array(4);
    block[0] = 0x81; new DataView(block.buffer).setInt16(1, at - origin);
    block[3] = sample.key ? 0x80 : 0;
    blocks.push(element(0xa3, block, sample.bytes));
  }
  if (blocks.length) clusters.push(element(0x1f43b675, number(0xe7, origin), ...blocks));
  return new Blob([header, element(0x18538067, info, tracks, ...clusters)], {type: "video/webm"});
}

async function renderRewindVideo(source, {signal, progress = () => {}} = {}) {
  const width = 1920, height = 1080, fps = 30;
  if (!window.VideoEncoder || !window.VideoFrame)
    throw new Error("This browser cannot create video here. Open this page in a recent Chrome or Edge and try again.");
  const config = {width, height, framerate: fps, bitrate: 3200000, latencyMode: "realtime"};
  let supported;
  for (const codec of [{codec: "avc1.420028", avc: {format: "avc"}}, {codec: "vp09.00.40.08"}]) {
    try { supported = await VideoEncoder.isConfigSupported({...config, ...codec}); }
    catch { continue; }
    if (supported.supported) break;
  }
  if (!supported?.supported)
    throw new Error("This browser cannot encode video. Open this page in a recent Chrome or Edge and try again.");
  const mp4 = supported.config.codec.startsWith("avc1");
  const checkCancelled = () => { if (signal?.aborted) throw new DOMException("Cancelled", "AbortError"); };
  checkCancelled();
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  frame.style.cssText = `position:fixed;left:-10000px;top:0;width:${width}px;height:${height}px;border:0;pointer-events:none`;
  let encoder;
  try {
    const loaded = new Promise((resolve, reject) => {
      frame.onload = resolve;
      frame.onerror = () => reject(new Error("The video renderer could not open. Please try again."));
    });
    frame.srcdoc = source.replace("<head>", "<head><script>window.REWIND_EXPORT=true;<\/script>");
    document.body.append(frame);
    await loaded;
    const view = frame.contentWindow, doc = frame.contentDocument;
    if (!view.rewindRenderFrame) throw new Error("The video renderer could not start. Please try again.");
    await doc.fonts.ready;
    const exportStyle = doc.createElement("style");
    exportStyle.textContent = `
      *{animation:none!important;transition:none!important;cursor:none!important}
      body:not(.not-started) :is(footer,.footnote,.primary,.intro-note,
        .scene-hint,.session-list,#about-button,#assets-button,#music,.video-status,.video-cancel,
        .recap-actions,.format-toggle,.again-row,.finale-actions,.share-top-row,.share-how,#share-check,.share-paste,.share-head p,.card-hint,.why-persona,.why-text,.tidy-actions,.agent-tip,.identity-pop,.chevron,.milestone-skip,
        #map-skip,.map-nav,.map-hits,.map-card,.map-notch,#story-skip,#story-music,.story-nav,.pcard-turn){visibility:hidden!important}
      aside{scrollbar-width:none}
      #recap{scrollbar-width:none}
      /* The share pop-up: the page and its header fade behind it as under the
         modal's near-solid backdrop on screen (4% through), and without its buttons it is
         the heading over the card. */
      body.video-share :is(header,.recap-content>:not(.share-dialog)){opacity:.04}
      body.video-share .share-dialog .finale-card{grid-template-columns:calc(var(--card-h)*.8);grid-template-rows:auto auto;
        grid-template-areas:"head" "card";justify-items:start;gap:24px;padding:48px}
      body.video-share .share-dialog :is(.format-toggle,.share-top-row,.share-paste,.share-block){display:none!important}
      #close-share.is-pressed{transform:scale(.9);background:#16092317;border-color:var(--cream);color:var(--cream)}
    `;
    doc.head.append(exportStyle);
    // Canvases are painted as images, so the canvas element selector becomes img. Only the
    // bare element name: a class or id such as .map-canvas keeps its name, or the image
    // loses its size and a high-density (Retina) canvas shows zoomed in.
    const styles = [...doc.querySelectorAll("style")].map(s => s.textContent).join("\n")
      .replace(/(?<![\w-])canvas(?![\w-])/g, "img");
    // The page styles, with any embedded font data (about 1 MB), never change
    // between frames. Serialize and URL-encode them once; paint() only encodes
    // the part of each frame that moves.
    const styleElement = doc.createElement("style");
    styleElement.textContent = styles;
    const encodedStyle = encodeURIComponent(new XMLSerializer().serializeToString(styleElement));
    const encodedOpen = encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><foreignObject width="100%" height="100%">`);
    const encodedClose = encodeURIComponent("</foreignObject></svg>");
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d", {alpha: false});
    const samples = [];
    let description, failure;
    encoder = new VideoEncoder({
      output(chunk, metadata) {
        if (metadata.decoderConfig?.description) {
          const value = metadata.decoderConfig.description;
          description = new Uint8Array(value.buffer || value, value.byteOffset || 0, value.byteLength).slice();
        }
        if (chunk.timestamp < 0) return;
        const bytes = new Uint8Array(chunk.byteLength); chunk.copyTo(bytes);
        samples.push({bytes, key: chunk.type === "key", timestamp: chunk.timestamp});
      },
      error(error) { failure = error; }
    });
    encoder.configure(supported.config);
    // The film shows one layer at a time: the replay and card page (.shell), or the
    // access map or the pack, which open over it outside .shell.
    const layers = {map: doc.getElementById("map"), story: doc.getElementById("story"), shell: doc.querySelector(".shell")};
    async function paint() {
      checkCancelled();
      const root = doc.createElement("body");
      root.setAttribute("xmlns", "http://www.w3.org/1999/xhtml");
      root.setAttribute("class", doc.body.className);
      root.style.cssText = `width:${width}px;height:${height}px;background:#eeede7;color:#160923;font:14px "Haffer","Helvetica Neue",Helvetica,Arial,sans-serif`;
      const layer = layers.map && !layers.map.hidden ? layers.map
        : layers.story && !layers.story.hidden ? layers.story : layers.shell;
      const shell = layer.cloneNode(true); root.append(shell);
      const originals = layer.querySelectorAll("canvas");
      shell.querySelectorAll("canvas").forEach((copy, i) => {
        const image = doc.createElement("img");
        for (const attribute of copy.attributes) image.setAttribute(attribute.name, attribute.value);
        // A canvas inside a hidden part (display: none) cannot show in the frame,
        // so it is not encoded; the share card alone is a large PNG per frame.
        if (originals[i].getClientRects().length) image.src = originals[i].toDataURL();
        copy.replaceWith(image);
      });
      // A range input's live value is a property, not a serialized attribute.
      if (layer === layers.shell)
        shell.querySelector("#timeline").setAttribute("value", doc.querySelector("#timeline").value);
      // The style element goes first inside <body>, after its opening tag.
      const markup = new XMLSerializer().serializeToString(root);
      const split = markup.indexOf(">") + 1;
      const image = new Image();
      image.src = "data:image/svg+xml;charset=utf-8," + encodedOpen +
        encodeURIComponent(markup.slice(0, split)) + encodedStyle +
        encodeURIComponent(markup.slice(split)) + encodedClose;
      await image.decode();
      context.drawImage(image, 0, 0);
    }
    let frameNumber = 0;
    const encode = () => {
      const video = new VideoFrame(canvas, {timestamp: Math.round(frameNumber * 1000000 / fps),
        duration: Math.round(1000000 / fps)});
      try { encoder.encode(video, {keyFrame: frameNumber % (fps * 2) === 0}); }
      finally { video.close(); }
      frameNumber++;
    };
    await paint();
    // Let rate control settle on the cover before retaining the first keyframe.
    // These negative timestamps never enter the downloaded video.
    for (let i = -fps * 2; i < 0; i++) {
      checkCancelled();
      const video = new VideoFrame(canvas, {timestamp: Math.round(i * 1000000 / fps),
        duration: Math.round(1000000 / fps)});
      try { encoder.encode(video, {keyFrame: i === -fps * 2}); }
      finally { video.close(); }
      if (encoder.encodeQueueSize > 8) await encoder.flush();
    }
    await encoder.flush();
    for (let i = 0; i < fps * 2; i++) encode();
    doc.getElementById("start").click();
    // The replay up to the card page, the map, the pack, the share pop-up and the card
    // page. The on-screen estimate leaves the map and pack out (there they wait for the viewer).
    const parts = view.rewindVideoParts();
    const estimate = parts.replay + parts.map + parts.pack + parts.share + parts.card;
    // Drive the same animation with exact frame times, independent of render speed.
    let tick = 0;
    do {
      checkCancelled();
      view.rewindRenderFrame(1 + tick * 1000 / fps);
      await paint();
      if (failure) throw failure;
      encode();
      if (encoder.encodeQueueSize > 8) await encoder.flush();
      tick++;
      if (tick % fps === 0) {
        progress(Math.min(.99, tick / fps / estimate));
        await new Promise(resolve => setTimeout(resolve, 0));
      }
      if (tick > (estimate + 10) * fps)
        throw new Error("The replay did not finish. Please try again.");
    } while (!view.rewindPlayback().finished);
    await encoder.flush();
    checkCancelled();
    if (failure) throw failure;
    if ((mp4 && !description) || samples.length !== frameNumber ||
        samples.some((s, i) => i && s.timestamp <= samples[i - 1].timestamp))
      throw new Error("The video could not be completed. Please try again.");
    progress(1);
    return mp4 ? rewindMP4(samples, description, width, height, fps)
      : rewindWebM(samples, width, height, fps);
  } finally {
    if (encoder && encoder.state !== "closed") encoder.close();
    frame.remove();
  }
}

function installRewindVideo(source) {
  const link = document.getElementById("download-video");
  const cancel = document.getElementById("cancel-video");
  const status = document.getElementById("video-status");
  let controller, readyURL;
  link.href = "#";
  link.hidden = false;
  link.download = "my-rewind.mp4";
  cancel.onclick = () => controller?.abort();
  link.onclick = async event => {
    if (readyURL) return;
    event.preventDefault();
    if (controller) return;
    controller = new AbortController();
    link.setAttribute("aria-disabled", "true");
    cancel.hidden = false;
    status.textContent = "Creating your video locally. You can keep this page open while it finishes.";
    try {
      const video = await renderRewindVideo(source, {
        signal: controller.signal,
        progress: fraction => { status.textContent = `Creating your video: ${Math.round(fraction * 100)}%`; }
      });
      readyURL = URL.createObjectURL(video);
      link.href = readyURL;
      link.download = video.type === "video/mp4" ? "my-rewind.mp4" : "my-rewind.webm";
      status.textContent = "Your video is ready. Use Save My Video to save another copy.";
      link.click();
      // The summary page offers "Post with: Video" only once a video was saved.
      document.dispatchEvent(new CustomEvent("rewind-video-saved"));
    } catch (error) {
      status.textContent = error.name === "AbortError" ? "Video canceled. You can try again."
        : error.message;
    } finally {
      controller = null;
      link.removeAttribute("aria-disabled");
      cancel.hidden = true;
    }
  };
  window.addEventListener("pagehide", () => {
    controller?.abort();
    if (readyURL) URL.revokeObjectURL(readyURL);
  });
}
