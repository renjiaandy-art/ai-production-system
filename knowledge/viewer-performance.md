# Viewer Performance

Lessons from a "the system is laggy on the LAN" complaint on a fast machine.

- ✅ The lag was not the network. A tube sheet with 800–1000 holes was triangulated (earcut) in the
  browser's main thread: 1.7 s freeze. Fix: `pipe/premesh.py` pre-triangulates extruded shapes with more
  than 1500 ring points into `mesh.bin` at import time (shape keeps `profile`/`holes` and gets an `m` key).
  Main-thread block dropped to 0.17 s.
- ✅ A0 customer PDFs rendered by pdf.js in the browser are slow. Fix: `pipe/dwprev.py` renders every page
  once to a 6000 px grayscale PNG (`web/d/<code>/dwprev/`), the viewer draws from that.
- ✅ Thousands of tubes must be **one merged mesh**, not thousands of objects.
- 🟡 Check the server's link speed: a wired port that negotiated 100 Mb/s and a jittery Wi-Fi made it worse.
- Measure with headless Chrome (CDP performance profile) before guessing.
