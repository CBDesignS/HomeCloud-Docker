const dialog = document.querySelector('dialog');
let field;
const get = id => document.getElementById(id);
const create = get('create');
const rows = get('rows');
const changed = () => get('saved')?.remove();
get('settings').oninput = changed;
get('add').onclick = () => {
  rows.append(get('entry').content.cloneNode(true));
  rows.lastElementChild.querySelector('input').focus();
  changed();
};
rows.onclick = event => {
  const row = event.target.closest('.entry');
  if (event.target.matches('.remove')) {
    row.remove();
    changed();
  } else if (event.target.matches('.browse')) {
    field = row.querySelector('[name=path]');
    creating(false);
    dialog.showModal();
    openFolder(field.value === '.' ? '' : field.value);
  }
};
const up = document.querySelector('#up');
const select = document.querySelector('#select');
const list = document.querySelector('#children');
const notice = document.querySelector('#notice');
let current = '';
let requestId = 0;

async function openFolder(path) {
  const id = ++requestId;
  get('new').disabled = true;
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
    get('new').disabled = false;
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

function creating(active) {
  create.hidden = !active;
  for (const node of [list, get('actions'), up, get('new')]) node.hidden = active;
  notice.textContent = '';
  create.reset();
  if (active) create.elements.new.focus();
}
get('new').onclick = () => creating(true);
get('back').onclick = () => creating(false);
create.onsubmit = async event => {
  event.preventDefault();
  const id = ++requestId;
  const submit = create.querySelector('button:last-child');
  submit.disabled = get('back').disabled = true;
  try {
    const body = new URLSearchParams({
      path: current, new: create.elements.new.value, csrf: get('settings').elements.csrf.value
    });
    const response = await fetch('/folders', {method: 'POST', body});
    const data = await response.json();
    if (id !== requestId) return;
    if (!response.ok) {
      notice.textContent = data.error;
      return;
    }
    creating(false);
    await openFolder(data.path);
  } catch {
    notice.textContent = 'Could not confirm creation. Reopen the folder to check.';
  } finally {
    submit.disabled = get('back').disabled = false;
  }
};
up.onclick = () => openFolder(current.split('/').slice(0, -1).join('/'));
select.onclick = () => {
  field.value = current || '.';
  changed();
  dialog.close();
};
document.querySelector('#cancel').onclick = () => dialog.close();
