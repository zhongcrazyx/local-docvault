// Keep the saved payload identical to the query string, without pagination or document IDs.
export function filtersFor(state) {
  return {
    q: state.q.trim(), category: state.category, mount_id: state.mountId,
    fmt: state.fmt, tag: state.tag, starred: state.starred, sort: state.sort,
    modified_from: state.modifiedFrom, modified_to: state.modifiedTo,
  };
}

export function installSearchTools({ $, state, t, api, showToast, refreshList }) {
  const dateDialog = $('dateDialog');
  const saveDialog = $('saveDialog');
  let saved = [];

  for (const dialog of [dateDialog, saveDialog]) {
    dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
  }

  $('btnDates').addEventListener('click', () => {
    $('modifiedFrom').value = state.modifiedFrom;
    $('modifiedTo').value = state.modifiedTo;
    $('dateError').textContent = '';
    dateDialog.showModal();
  });

  function setDates(from, to) {
    if (from && to && from > to) {
      $('dateError').textContent = t('invalidRange');
      return;
    }
    state.modifiedFrom = from;
    state.modifiedTo = to;
    state.page = 1;
    dateDialog.close();
    refreshList();
  }

  $('dateForm').addEventListener('submit', (event) => {
    event.preventDefault();
    setDates($('modifiedFrom').value, $('modifiedTo').value);
  });
  $('clearDates').addEventListener('click', () => setDates('', ''));

  function restore(filters) {
    Object.assign(state, {
      q: filters.q || '', category: filters.category || '', mountId: filters.mount_id || '',
      fmt: filters.fmt || '', tag: filters.tag || '', starred: !!filters.starred,
      modifiedFrom: filters.modified_from || '', modifiedTo: filters.modified_to || '',
      sort: filters.sort || 'mtime_desc', page: 1,
    });
    $('searchInput').value = state.q;
    $('sortSelect').value = state.sort;
    refreshList();
  }

  function renderSaved() {
    $('savedSection').hidden = !saved.length;
    const list = $('savedSearches');
    list.replaceChildren();
    const current = filtersFor(state);
    for (const item of saved) {
      const row = document.createElement('div');
      row.className = 'saved-row';
      const open = document.createElement('button');
      open.type = 'button';
      open.className = 'nav-item';
      const active = Object.keys(current).every(key => current[key] === item.filters[key]);
      open.classList.toggle('active', active);
      open.setAttribute('aria-pressed', String(active));
      open.title = item.name;
      const label = document.createElement('span');
      label.textContent = item.name;
      open.appendChild(label);
      open.addEventListener('click', () => restore(item.filters));

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-icon';
      remove.textContent = '×';
      remove.title = t('removeSearch', item.name);
      remove.setAttribute('aria-label', remove.title);
      remove.addEventListener('click', async () => {
        if (!window.confirm(t('confirmRemove', item.name))) return;
        remove.disabled = true;
        try {
          await api('/api/searches/' + item.id, { method: 'DELETE' });
          await reloadSaved();
        } catch (err) {
          showToast(err.message);
        } finally {
          remove.disabled = false;
        }
      });
      row.append(open, remove);
      list.appendChild(row);
    }
  }

  let revision = 0;
  async function reloadSaved() {
    const seq = ++revision;
    try {
      const result = await api('/api/searches');
      if (seq !== revision) return;
      saved = result.items;
      renderSaved();
    } catch (err) {
      showToast(err.message);
    }
  }

  $('btnSaveSearch').addEventListener('click', () => {
    $('searchName').value = state.q.trim().slice(0, 80);
    $('saveError').textContent = '';
    saveDialog.showModal();
    $('searchName').select();
  });
  $('saveForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const name = $('searchName').value.trim();
    if (!name) {
      $('saveError').textContent = t('nameRequired');
      return;
    }
    $('confirmSave').disabled = true;
    try {
      await api('/api/searches', {
        method: 'POST', body: JSON.stringify({ name, filters: filtersFor(state) }),
      });
      saveDialog.close();
      await reloadSaved();
      showToast(t('searchSaved', name));
    } catch (err) {
      $('saveError').textContent = err.status === 409 ? t('duplicateName') : err.message;
    } finally {
      $('confirmSave').disabled = false;
    }
  });

  reloadSaved();
  return renderSaved;
}
