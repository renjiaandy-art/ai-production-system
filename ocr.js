ObjC.import('Vision'); ObjC.import('AppKit'); ObjC.import('Foundation');
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]);
  const req = $.VNRecognizeTextRequest.alloc.init;
  req.recognitionLevel = 0; // accurate
  req.usesLanguageCorrection = true;
  req.recognitionLanguages = $(['zh-Hans', 'en-US']);
  const h = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
  const err = Ref();
  h.performRequestsError($([req]), err);
  const res = req.results; const out = [];
  for (let i = 0; i < res.count; i++) {
    const o = res.objectAtIndex(i); const c = o.topCandidates(1).objectAtIndex(0); const b = o.boundingBox;
    out.push({ t: c.string.js, c: c.confidence, x: b.origin.x, y: b.origin.y, w: b.size.width, h: b.size.height });
  }
  return JSON.stringify(out);
}
