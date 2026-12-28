(() => {
  const element = document.getElementById('missingScheduleModal');
  if (!element || !window.bootstrap) return;
  const list = element.querySelector('[data-missing-schedule-list]');
  const error = element.querySelector('[data-missing-schedule-error]');
  const modal = bootstrap.Modal.getOrCreateInstance(element, {backdrop: 'static', keyboard: false});
  const dateFormatter = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Amsterdam'});
  let checkedDay = '';
  let checking = false;
  let acknowledging = 0;
  let revision = 0;

  function showPending() {
    if (list.childElementCount && !document.querySelector('.modal.show')) modal.show();
  }

  async function acknowledge(athlete, action, row) {
    row.querySelectorAll('button').forEach(button => button.disabled = true);
    acknowledging += 1;
    revision += 1;
    error.hidden = true;
    try {
      const response = await fetch(element.dataset.url, {
        method: 'POST', credentials: 'same-origin',
        headers: {'X-CSRFToken': element.dataset.csrf},
        body: new URLSearchParams({athlete: athlete.id, action, day: checkedDay}),
      });
      if (response.status === 409) {
        checkedDay = '';
        return;
      }
      if (!response.ok) throw new Error('Could not save your choice. Please try again.');
      row.remove();
      if (!list.childElementCount) modal.hide();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      acknowledging -= 1;
      row.querySelectorAll('button').forEach(button => button.disabled = false);
      if (!checkedDay) check();
    }
  }

  function render(athletes) {
    list.replaceChildren();
    error.hidden = true;
    for (const athlete of athletes) {
      const row = document.createElement('li');
      row.className = 'd-flex flex-wrap align-items-center gap-2 py-2 border-bottom';
      row.dataset.athleteId = String(athlete.id);
      const name = document.createElement('span');
      name.className = 'me-auto';
      name.textContent = athlete.name;
      row.append(name);
      const buttons = document.createElement('div');
      buttons.className = 'd-flex gap-1 ms-auto';
      for (const [action, label] of [['noted', 'Noted'], ['month_off', '1 month off']]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-sm btn-outline-secondary';
        button.textContent = label;
        button.addEventListener('click', () => acknowledge(athlete, action, row));
        buttons.append(button);
      }
      row.append(buttons);
      list.append(row);
    }
    if (athletes.length) showPending();
    else if (element.classList.contains('show')) modal.hide();
  }

  async function check() {
    if (document.hidden || checking || acknowledging ||
        (checkedDay === dateFormatter.format(new Date()) && !list.childElementCount)) return;
    checking = true;
    const requestRevision = revision;
    try {
      const response = await fetch(element.dataset.url, {credentials: 'same-origin', cache: 'no-store'});
      if (response.status === 403) {
        // Access to this coach was revoked while the page was open.
        checkedDay = dateFormatter.format(new Date());
        render([]);
        return;
      }
      if (!response.ok) return;
      const data = await response.json();
      if (requestRevision !== revision || acknowledging) return;
      const sameAthletes = data.athletes.length === list.childElementCount &&
        data.athletes.every((athlete, index) => String(athlete.id) === list.children[index].dataset.athleteId);
      if (checkedDay !== data.day || !sameAthletes) render(data.athletes);
      checkedDay = data.day;
    } catch (_) {
      // Retry on the next timer or when the app returns to the foreground.
    } finally {
      checking = false;
    }
  }

  element.addEventListener('shown.bs.modal', () => {
    if (!list.childElementCount) modal.hide();
  });
  document.addEventListener('hidden.bs.modal', showPending);
  document.addEventListener('visibilitychange', check);
  window.addEventListener('pageshow', check);
  window.addEventListener('focus', check);
  setInterval(check, 30000);
  document.addEventListener('DOMContentLoaded', check);
})();
