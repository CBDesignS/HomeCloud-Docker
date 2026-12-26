const dialog = document.querySelector('dialog');
const field = document.querySelector('#folder');
const up = document.querySelector('#up');
const select = document.querySelector('#select');
const list = document.querySelector('#children');
const notice = document.querySelector('#notice');
let current = '';
let requestId = 0;

async function openFolder(path) {
  const id = ++requestId;
  select.disabled = true;
  up.disabled = true;
  notice.textContent = 'Loading folders…';
  list.replaceChildren();
  try {
    const response = await fetch('/folders?' + new URLSearchParams({path}));
    const data = await response.json();
    if (id !== requestId) return;
    if (!response.ok) throw new Error();
    current = path;
    document.querySelector('#path').textContent = ['Storage root', ...path.split('/').filter(Boolean)].join(' / ');
    up.disabled = !path;
    select.disabled = false;
    notice.textContent = data.children.length ? '' : 'No subfolders here.';
    for (const name of data.children) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = name;
      button.onclick = () => openFolder(path ? path + '/' + name : name);
      list.append(button);
    }
    list.scrollTop = 0;
  } catch {
    if (id !== requestId) return;
    if (path) {
      await openFolder('');
      if (requestId === id + 1 && !select.disabled)
        notice.textContent = 'Could not open that folder. Showing the storage root.';
    } else {
      notice.textContent = 'Cannot read storage. Check permissions or refresh setup.';
    }
  }
}

document.querySelector('#browse').onclick = () => {
  dialog.showModal();
  openFolder(field.value);
};
up.onclick = () => openFolder(current.split('/').slice(0, -1).join('/'));
select.onclick = () => {
  field.value = current;
  dialog.close();
};
document.querySelector('#cancel').onclick = () => dialog.close();
