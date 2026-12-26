// A fragment stays out of HTTP request URLs. Clear it before submitting.
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has('setup')) {
  history.replaceState(null, '', location.pathname);
  const input = document.querySelector('input[name="code"]');
  const value = fragment.get('setup');
  if (input && /^[A-Z2-9]{4}(-[A-Z2-9]{4}){2}$/.test(value)) {
    input.value = value;
    input.form.requestSubmit();
  }
}
const timer = document.querySelector('#remaining');
if (timer) {
  const deadline = Date.now() + Number(timer.dataset.ms);
  function update() {
    const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    timer.textContent = seconds ? 'Finish setup within ' + seconds + ' seconds.' :
      'Setup expired. Reload and use the newest code in the container logs.';
  }
  update();
  setInterval(update, 1000);
}
