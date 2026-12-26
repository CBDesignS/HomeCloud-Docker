for (const group of document.querySelectorAll('fieldset')) {
  const all = group.querySelector('.all');
  const boxes = [...group.querySelectorAll('[name=allowed]')];
  function sync() {
    all.checked = boxes.length > 0 && boxes.every(box => box.checked);
    all.indeterminate = !all.checked && boxes.some(box => box.checked);
  }
  all.onchange = () => boxes.forEach(box => box.checked = all.checked);
  group.addEventListener('change', sync);
  sync();
}
for (const button of document.querySelectorAll('[value=revoke]')) {
  button.onclick = () => confirm('Revoke this phone’s access? Its files will stay in place.');
}
const pairing = document.querySelector('#pairing');
if (pairing) {
  const end = Date.now() + Number(pairing.dataset.seconds) * 1000;
  function tick() {
    const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
    document.querySelector('#timer').textContent =
      'Expires in ' + Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0');
    if (!left) location.replace('/devices');
  }
  tick();
  setInterval(tick, 1000);
  setInterval(async () => {
    try {
      const response = await fetch('/devices/pending');
      if (response.status === 403 || (response.ok && !(await response.json()).active))
        location.replace('/devices');
    } catch { /* The server enforces expiry even if this page goes offline. */ }
  }, 3000);
}
