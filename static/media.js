(() => {
  const viewer = document.querySelector('#media-viewer');
  const more = document.querySelector('#more-media');
  const grid = document.querySelector('#gallery .gallery');
  const image = viewer.querySelector('img');
  const video = viewer.querySelector('video');
  const caption = viewer.querySelector('.media-title');
  const prev = viewer.querySelector('.prev');
  const next = viewer.querySelector('.next');
  const digits = n => Number(n).toLocaleString('fa-IR');
  const items = () => [...document.querySelectorAll('.media-preview')];
  let current = 0;
  let loading = false;

  function report(message = '') {
    for (const prompt of document.querySelectorAll('.media-problem')) {
      prompt.textContent = message;
      prompt.hidden = !message;
    }
  }

  async function loadMore() {
    if (!more || more.hidden || loading) return false;
    loading = true;
    more.disabled = true;
    more.setAttribute('aria-busy', 'true');
    report();
    try {
      const query = new URLSearchParams({offset: grid.childElementCount, version: more.dataset.version});
      const response = await fetch('/gallery/page?' + query);
      if (response.status === 409) {
        report('گالری تغییر کرده است. صفحه را تازه کنید.');
        return false;
      }
      if (!response.ok) throw new Error();
      const last = grid.lastElementChild;
      grid.insertAdjacentHTML('beforeend', await response.text());
      const count = grid.childElementCount;
      more.querySelector('bdi').textContent = digits(count) + ' / ' + digits(more.dataset.total);
      more.hidden = count >= Number(more.dataset.total);
      if (!viewer.open) last.nextElementSibling?.focus({preventScroll:true});
      return count > 0;
    } catch {
      report('بارگیری انجام نشد. دوباره امتحان کنید.');
      return false;
    } finally {
      loading = false;
      more.disabled = false;
      more.removeAttribute('aria-busy');
    }
  }
  more?.addEventListener('click', loadMore);

  function stopVideo() {
    if (!video.hasAttribute('src')) return;
    video.pause();
    video.removeAttribute('src');
    video.load();
  }

  function show(index) {
    const list = items();
    current = (index + list.length) % list.length;
    const target = list[current];
    const poster = target.querySelector('img');
    const isVideo = target.hasAttribute('data-video');
    stopVideo();
    image.hidden = isVideo;
    video.hidden = !isVideo;
    prev.hidden = next.hidden = list.length === 1;
    caption.textContent = target.dataset.caption || poster.alt;
    if (isVideo) {
      video.poster = poster.src;
      video.setAttribute('aria-label', poster.alt);
      video.src = target.href;
      video.play().catch(() => { /* The phone may require a tap on its player. */ });
    } else {
      image.alt = poster.alt;
      image.src = target.href;
    }
  }

  async function step(direction) {
    const newIndex = current + direction;
    if (newIndex === items().length && more && !more.hidden) {
      const loaded = await loadMore();
      if (!loaded || !viewer.open || current !== newIndex - 1) return;
    }
    show(newIndex);
  }

  document.addEventListener('click', event => {
    const link = event.target.closest('.media-preview');
    if (!link || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    viewer.showModal();
    show(items().indexOf(link));
  });
  viewer.addEventListener('close', stopVideo);
  viewer.querySelector('.close').onclick = () => viewer.close();
  next.onclick = () => step(1);
  prev.onclick = () => step(-1);
  viewer.onkeydown = event => {
    if (event.target === video) return;
    if (event.key === 'ArrowLeft') step(1);
    if (event.key === 'ArrowRight') step(-1);
  };
  let touchStart;
  image.ontouchstart = event => touchStart = event.touches[0].clientX;
  image.ontouchend = event => {
    const dx = event.changedTouches[0].clientX - touchStart;
    if (Math.abs(dx) > 55) step(Math.sign(dx));
  };

  const form = document.querySelector('#media-upload');
  if (!form) return;
  const picker = form.elements.media;
  const queue = document.querySelector('#media-queue');
  const publish = document.querySelector('#publish-media');
  const status = document.querySelector('#upload-status');
  const library = document.querySelector('#media-list');
  const editor = document.querySelector('#media-editor');
  const edit = editor.querySelector('form');
  const feedback = document.querySelector('#media-feedback');
  const jobs = new Map();

  library.querySelectorAll('.media-edit').forEach(button => {
    button.addEventListener('click', () => {
      const link = button.parentElement.querySelector('.media-preview');
      edit.reset();
      edit.elements.index.value = Number(button.dataset.position) - 1;
      edit.elements.position.value = button.dataset.position;
      edit.elements.caption.value = link.dataset.caption;
      edit.querySelector('.edit-poster').src = link.querySelector('img').src;
      edit.querySelector('.media-picker span').textContent = 'جایگزینی عکس یا ویدیو';
      editor.showModal();
    });
  });
  edit.querySelector('.round').onclick = () => editor.close();
  edit.elements.media.addEventListener('change', () => {
    edit.querySelector('.media-picker span').textContent =
      edit.elements.media.files[0]?.name || 'جایگزینی عکس یا ویدیو';
  });
  edit.onsubmit = event => {
    if (event.submitter?.value === 'remove' && !confirm('این نمونه‌کار از گالری حذف شود؟')) {
      event.preventDefault();
      return;
    }
    edit.querySelector('[role=status]').hidden = false;
    edit.inert = true;
  };

  function updateButton() {
    publish.hidden = jobs.size === 0;
    publish.textContent = 'ذخیره ' + digits(jobs.size) + ' فایل در گالری';
  }

  picker.multiple = true;
  picker.required = false;
  updateButton();
  picker.addEventListener('change', () => {
    for (const file of picker.files) {
      const row = document.querySelector('#queued-item').content.firstElementChild.cloneNode(true);
      row.querySelector('bdi').textContent = file.name;
      row.querySelector('button').onclick = () => {
        jobs.delete(row);
        row.remove();
        updateButton();
      };
      jobs.set(row, file);
      queue.append(row);
    }
    picker.value = '';
    updateButton();
  });

  function send(row, file) {
    return new Promise(resolve => {
      const payload = new FormData();
      payload.set('token', form.elements.token.value);
      payload.set('version', form.elements.version.value);
      payload.set('action','add');
      payload.set('caption', row.querySelector('input').value);
      payload.set('media', file);
      const note = row.querySelector('small');
      const progress = row.querySelector('progress');
      const xhr = new XMLHttpRequest();
      xhr.open('POST', form.getAttribute('action'));
      xhr.responseType = 'json';
      xhr.setRequestHeader('Accept','application/json');
      xhr.upload.onprogress = event => {
        if (event.lengthComputable) progress.value = 100 * event.loaded / event.total;
        if (progress.value >= 100) note.textContent = 'در حال پردازش…';
      };
      xhr.onloadend = () => {
        const saved = xhr.status === 200 && xhr.response?.version;
        if (saved) {
          form.elements.version.value = xhr.response.version;
          jobs.delete(row);
          row.remove();
        } else {
          progress.hidden = true;
          note.textContent = xhr.response?.message || 'بارگذاری انجام نشد. اتصال و ورود به مدیریت را بررسی کنید.';
        }
        resolve(Boolean(saved));
      };
      note.textContent = 'در حال بارگذاری…';
      progress.hidden = false;
      xhr.send(payload);
    });
  }

  form.onsubmit = async event => {
    event.preventDefault();
    if (!jobs.size || publish.disabled) return;
    publish.disabled = true;
    picker.disabled = true;
    queue.inert = library.inert = true;
    status.hidden = false;
    const batch = [...jobs.entries()];
    let saved = 0;
    // Each file gets a separate upload. Insert from the end to keep the selection order.
    for (const [row, file] of batch.reverse()) {
      status.textContent = digits(saved) + ' از ' + digits(batch.length) + ' فایل ذخیره شد.';
      if (await send(row, file)) saved++;
    }
    if (!jobs.size) {
      location.assign('/admin?section=media');
      return;
    }
    status.textContent = digits(jobs.size) + ' فایل نیاز به بررسی دارد.';
    if (saved) {
      const current = await fetch('/admin?section=media').catch(() => null);
      if (current?.ok) {
        const page = new DOMParser().parseFromString(await current.text(), 'text/html');
        const updated = page.querySelector('.media-stats');
        if (updated) document.querySelector('.media-stats').replaceWith(updated);
      }
      feedback.hidden = false;
      const link = document.createElement('a');
      link.href = '/admin?section=media';
      link.textContent = 'مشاهدهٔ گالری جدید';