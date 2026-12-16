// Fetch chunks in order, verifying the complete byte count and digest before saving.
export async function downloadArchive(button, code) {
  if (button.dataset.busy) return;
  const label = button.textContent;
  button.dataset.busy = '1';
  try {
    if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(code)) throw Error('项目代号无效');
    const base = '/d/' + code + '/';
    const get = async path => {
      const r = await fetch(base + path, {cache:'no-store'});
      if (!r.ok) throw Error('HTTP ' + r.status);
      return r;
    };
    const {n, size, sha} = await (await get('archives.json')).json();
    if (!Number.isSafeInteger(n) || n < 1 || !Number.isSafeInteger(size) || size <= 0 ||
        !/^[0-9a-f]{64}$/i.test(sha)) throw Error('分包清单无效');
    const parts = [];
    for (let i = 0; i < n; i++) {
      button.textContent = '打包 ' + (i + 1) + ' / ' + n;
      parts.push(await (await get('archive' + i + '.bin')).blob());
    }
    const file = new Blob(parts, {type:'application/zip'});
    if (file.size !== size) throw Error('文件不完整');
    if (window.crypto?.subtle) {
      const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
      const digest = Array.from(new Uint8Array(bytes), v => v.toString(16).padStart(2,'0')).join('');
      if (digest !== sha.toLowerCase()) throw Error('文件校验失败');
    }
    const a = document.createElement('a');
    a.download = code + '_全部资料.zip';
    a.href = URL.createObjectURL(file);
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  } finally {
    button.textContent = label;
    delete button.dataset.busy;
  }
}
