(() => {
  const panel = document.querySelector('.schedule-admin');
  if (!panel) return;

  const weekly = panel.querySelector('#sch-week');
  const special = panel.querySelector('#sch-special');
  const status = panel.querySelector('#sch-status');
  const rows = [...weekly.querySelectorAll('.sch-window')];
  let dirty = false;

  function clockLabel(minute) {
    return [Math.floor(minute / 60), minute % 60]
      .map(value => String(value).padStart(2, '0'))
      .join(':').replace(/\d/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit]);
  }

  // Build one shared 15-minute menu to keep the mobile page small.
  const options = document.createDocumentFragment();
  for (let minute = 0; minute <= 1440; minute += 15) {
    options.append(new Option(clockLabel(minute), minute));
  }
  for (const select of panel.querySelectorAll('[data-clock]')) {
    const initial = select.value;
    select.replaceChildren(options.cloneNode(true));
    select.value = initial;
    select.selectedOptions[0].defaultSelected = true;
  }

  function controls(row) {
    const field = name => row.querySelector('[data-clock="' + name + '"]');
    return {
      enabled: row.querySelector('[name$="_open"]'),
      split: row.querySelector('[name$="_break"]'),
      start: field('start'),
      end: field('end'),
      pause: field('pause'),
      resume: field('resume')
    };
  }

  function refresh(row) {
    const fields = controls(row);
    const enabled = fields.enabled.checked;
    const split = fields.split.checked;
    const start = Number(fields.start.value);
    const end = Number(fields.end.value);
    const pause = Number(fields.pause.value);
    const resume = Number(fields.resume.value);
    const error = row.querySelector('.sch-error');
    let warning = '';
    if (enabled && start >= end) {
      warning = 'ساعت پایان باید بعد از ساعت شروع باشد.';
    } else if (enabled && split && !(start < pause && pause < resume && resume < end)) {
      warning = 'شروع و پایان استراحت باید بین ساعت‌های کاری باشد.';
    }
    error.hidden = !warning;
    error.textContent = warning;
    row.querySelector('.sch-editor').hidden = !enabled;
    row.querySelector('.sch-pause-times').hidden = !split;
    const help = row.querySelector('.sch-help');
    if (help) help.hidden = enabled;
    let hours = 'تعطیل';
    if (enabled) {
      hours = clockLabel(start) + ' تا ' + clockLabel(end);
      if (split) {
        hours = clockLabel(start) + ' تا ' + clockLabel(pause) + ' و ' +
          clockLabel(resume) + ' تا ' + clockLabel(end);
      }
    }
    row.querySelector('.sch-preview').textContent = hours;
    return !warning;
  }

  function markDirty(message = '') {
    dirty = true;
    status.textContent = message;
    status.hidden = !message;
  }

  function prepareWindow(row) {
    const fields = controls(row);
    const details = row.querySelector('details');
    fields.enabled.onchange = () => {
      if (details) details.open = fields.enabled.checked;
    };
    fields.split.onchange = () => {
      const start = Number(fields.start.value);
      const end = Number(fields.end.value);
      if (Number(fields.pause.value) <= start || Number(fields.resume.value) >= end) {
        const half = Math.floor((start + end) / 30) * 15;
        if (end - start >= 45) {
          fields.pause.value = half;
          fields.resume.value = half + (end - half > 60 ? 60 : 15);
        }
      }
    };
    row.addEventListener('change', () => refresh(row));
    refresh(row);
  }
  panel.querySelectorAll('.sch-window').forEach(prepareWindow);

  weekly.addEventListener('input', () => markDirty());
  weekly.addEventListener('change', () => markDirty());
  rows.forEach(row => {
    row.querySelector('.sch-copy').onclick = () => {
      if (!refresh(row)) return;
      const source = controls(row);
      const targets = rows.filter(target => target !== row && controls(target).enabled.checked);
      for (const target of targets) {
        const fields = controls(target);
        fields.split.checked = source.split.checked;
        for (const key of ['start', 'end', 'pause', 'resume']) fields[key].value = source[key].value;
        refresh(target);
      }
      markDirty('ساعت‌ها کپی شد. برای اعمال، برنامه هفتگی را ذخیره کنید.');
    };
  });

  function validateWindow(event, row) {
    if (refresh(row)) return true;
    event.preventDefault();
    const details = row.querySelector('details');
    if (details) details.open = true;
    row.querySelector('.sch-error').scrollIntoView({block: 'center'});
    return false;
  }
  weekly.onsubmit = event => {
    if (!rows.every(row => validateWindow(event, row))) return;
    if (!rows.some(row => controls(row).enabled.checked) &&
        !confirm('همه روزهای هفته تعطیل می‌شوند. برنامه را ذخیره می‌کنید؟')) {
      event.preventDefault();
      return;
    }
    dirty = false;
  };

  function showSpecial(item) {
    if (dirty && !confirm('تغییرات برنامه هفتگی ذخیره نشده است. از این تغییرات صرف‌نظر می‌کنید؟')) return;
    if (dirty) {
      weekly.reset();
      rows.forEach(refresh);
      dirty = false;
      status.hidden = true;
    }
    special.reset();
    special.hidden = false;
    special.elements.original.value = item?.dataset.original || '';
    const from = special.elements.date_from;
    if (item) from.value = item.dataset.date;
    from.dispatchEvent(new Event('change', {bubbles:true}));
    special.elements.date_until.dispatchEvent(new Event('change', {bubbles:true}));
    const row = special.querySelector('.sch-window');
    const fields = controls(row);
    const windows = item ? JSON.parse(item.dataset.ranges) : [];
    fields.enabled.checked = windows.length > 0;
    fields.split.checked = windows.length > 1;
    if (windows.length) {
      fields.start.value = windows[0][0];
      fields.end.value = windows.at(-1)[1];
      if (fields.split.checked) {
        fields.pause.value = windows[0][1];
        fields.resume.value = windows[1][0];
      }
    }
    refresh(row);
    special.scrollIntoView({block:'start'});
  }
  panel.querySelector('#sch-add').onclick = () => showSpecial();
  panel.querySelector('#sch-close').onclick = () => {
    special.hidden = true;
    panel.querySelector('#sch-add').focus();
  };
  panel.querySelectorAll('.sch-edit').forEach(button => {
    button.onclick = () => showSpecial(button);
  });
  special.onsubmit = event => {
    validateWindow(event, special.querySelector('.sch-window'));
  };
  panel.querySelectorAll('.sch-remove').forEach(form => {
    form.onsubmit = () => confirm('برنامه ویژه این روز حذف و ساعت هفتگی جا