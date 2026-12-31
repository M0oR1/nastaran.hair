function persianDate(iso, options = {weekday:'long', day:'numeric', month:'long'}) {
  return new Date(iso + 'T12:00:00').toLocaleDateString('fa-IR', options);
}
for (const el of document.querySelectorAll('time')) {
  const iso = el.dateTime || el.textContent.trim();
  if (el.closest('.dates')) {
    const weekday = document.createElement('small');
    weekday.textContent = persianDate(iso, {weekday:'long'});
    el.replaceChildren(weekday, persianDate(iso, {day:'numeric', month:'short'}));
  } else {
    el.textContent = persianDate(iso, {day:'numeric', month:'long', year:'numeric'});
  }
}

function setupBooking(form) {
  const available = JSON.parse(document.querySelector('#available').textContent);
  const schedule = document.querySelector('#schedule');
  const contact = document.querySelector('#contact-fields');
  const chosen = document.querySelector('#chosen');
  const dates = form.querySelector('.dates');
  const times = form.querySelector('.times');
  const next = form.querySelector('#next');
  const day = form.elements.day;
  const digits = text => text.replace(/[0-9]/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit]);
  for (const label of times.querySelectorAll('span')) label.textContent = digits(label.textContent);
  const template = times.firstElementChild.cloneNode(true);
  function updateNext() {
    next.disabled = !times.querySelector(':checked');
  }
  function showDay(link) {
    day.value = link.querySelector('time').dateTime;
    dates.querySelector('[aria-current=date]')?.setAttribute('aria-current','false');
    link.setAttribute('aria-current','date');
    link.scrollIntoView({block:'nearest',inline:'center'});
    times.replaceChildren();
    for (const minutes of available[day.value]) {
      const label = template.cloneNode(true);
      const input = label.querySelector('input');
      input.checked = false;
      input.value = minutes;
      label.querySelector('span').textContent = digits([Math.floor(minutes/60),minutes%60]
        .map(n => String(n).padStart(2,'0')).join(':'));
      times.append(label);
    }
    updateNext();
  }
  dates.querySelectorAll('a').forEach(link => link.onclick = event => {
    event.preventDefault();
    showDay(link);
  });
  form.querySelectorAll('[data-direction]').forEach(button => button.onclick = () => {
    dates.scrollBy({left:Number(button.dataset.direction)*dates.clientWidth*0.8,behavior:'smooth'});
  });
  times.onchange = updateNext;
  function showContact(active) {
    contact.hidden = !active;
    schedule.hidden = active;
    if (active) {
      const selected = times.querySelector(':checked + span');
      chosen.querySelector('strong').textContent = persianDate(day.value) + ' · ' + selected.textContent;
      form.elements.customer.focus({preventScroll:true});
    }
    window.scrollTo(0,0);
  }
  next.onclick = () => {
    history.pushState({details:true}, '', '#details');
    showContact(true);
  };
  chosen.querySelector('button').onclick = () => history.back();
  window.onpopstate = event => showContact(Boolean(event.state?.details && times.querySelector(':checked')));
  form.elements.mobile.addEventListener('input', event => {
    event.target.value = event.target.value.replace(/[\s-]/g,'').replace(/^\+98/,'0');
  });
  next.hidden = false;
  chosen.hidden = false;
  contact.hidden = true;
  dates.querySelector('[aria-current=date]')?.scrollIntoView({inline:'center',block:'nearest'});
  updateNext();
  window.addEventListener('pageshow', () => {
    updateNext();
    if (history.state?.details && times.querySelector(':checked')) showContact(true);
  });
}
const reservation = document.querySelector('#reservation');
if (reservation) setupBooking(reservation);

const dock = document.querySelector('.dock');
if (dock) {
  const links = [...dock.querySelectorAll('a')];
  function updateDock() {
    const bottom = scrollY+innerHeight >= document.body.scrollHeight-4;
    const current = bottom ? links.at(-1) : links.filter(link =>
      document.querySelector(link.hash).getBoundingClientRect().top < innerHeight*0.35).at(-1);
    links.forEach(link => link.classList.toggle('current', link===current));
  }
  window.addEventListener('scroll', updateDock, {passive:true});
  updateDock();
}
const reveal = document.querySelector('#reveal');
if (reveal) reveal.onclick = () => {
  const password = document.querySelector('#password');
  const hidden = password.type === 'password';
  password.type = hidden ? 'text' : 'password';
  reveal.setAttribute('aria-pressed',String(hidden));
  reveal.firstElementChild.className = hidden ? 'bi bi-eye-slash' : 'bi bi-eye';
};
for (const file of document.querySelectorAll('#editor input[type=file]')) {
  file.onchange = () => {
    const label = file.closest('label');
    let preview = label.querySelector('img');
    if (!file.files[0]) return;
    if (!preview) {
      preview = new Image();
      preview.alt = file.name === 'logo' ? 'پیش‌نمایش لوگوی سربرگ' : 'پیش‌نمایش تصویر';
      if (file.name === 'logo') preview.className = 'logo-preview';
      label.prepend(preview);
    }
    if (preview.dataset.objectUrl) URL.revokeObjectURL(preview.dataset.objectUrl);
    preview.dataset.objectUrl = URL.createObjectURL(file.files[0]);
    preview.src = preview.dataset.objectUrl;
    if (file.name === 'logo') {
      const remove = document.querySelector('#editor input[name="logo_delete"]');
      if (remove) remove.checked = false;
    }
  };
}
