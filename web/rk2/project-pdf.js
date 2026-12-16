(async () => {
  const status = document.querySelector('[role=status]');
  const link = document.querySelector('a');
  const canvas = document.querySelector('canvas');
  const prev = document.querySelector('#prev'), next = document.querySelector('#next');
  const code = new URLSearchParams(location.search).get('code') || '';
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(code)) {
    status.textContent = '项目代号无效';
    return;
  }
  const file = code + '_全部图纸.pdf';
  document.title = file;
  link.href = '/d/' + code + '/' + encodeURIComponent(file);
  link.download = file;
  link.hidden = false;
  try {
    pdfjsLib.GlobalWorkerOptions.workerSrc = '/lib/pdfjs/pdf.worker.min.js';
    const doc = await pdfjsLib.getDocument(link.href).promise;
    let current = 1;
    async function show(n) {
      prev.disabled = next.disabled = true;
      try {
        const page = await doc.getPage(n);
        const size = page.getViewport({scale:1});
        const viewport = page.getViewport({scale:2400 / Math.max(size.width,size.height)});
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        await page.render({canvasContext:canvas.getContext('2d'),viewport}).promise;
        current = n;
        canvas.hidden = false;
        status.textContent = n + ' / ' + doc.numPages;
        window.scrollTo(0,0);
      } catch {
        status.textContent = '此页预览失败，可下载原图';
      } finally {
        prev.disabled = current === 1;
        next.disabled = current === doc.numPages;
      }
    }
    prev.onclick = () => show(current - 1);
    next.onclick = () => show(current + 1);
    await show(1);
  } catch {
    status.textContent = '无法预览，请核对图纸和登录状态';
  }
})();
