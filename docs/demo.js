const steps = document.querySelectorAll('[data-example]');
const samples = document.querySelectorAll('.sample');

function copyButton(button) {
  const label = button.querySelector('span');
  const icon = button.querySelector('use');
  const initial = label.textContent;
  let timer;

  function reset() {
    clearTimeout(timer);
    label.textContent = initial;
    icon.setAttribute('href', '#copy');
  }

  button.hidden = false;
  button.setAttribute('aria-live', 'polite');
  button.addEventListener('click', async () => {
    const code = document.querySelector(button.dataset.copy);
    reset();
    try {
      await navigator.clipboard.writeText(code.textContent);
      if (code.closest('[hidden]')) return;
      label.textContent = 'Copied';
      icon.setAttribute('href', '#check');
    } catch {
      if (code.closest('[hidden]')) return;
      // Local files and browsers with clipboard permissions disabled.
      window.getSelection().selectAllChildren(code);
      label.textContent = 'Text selected';
    }
    timer = setTimeout(reset, 2000);
  });
  return reset;
}

const resetCommand = copyButton(document.querySelector('.demo .copy'));
copyButton(document.querySelector('.source .copy'));

function showExample(id) {
  resetCommand();
  for (const step of steps) {
    step.setAttribute('aria-pressed', String(step.dataset.example === id));
  }
  for (const sample of samples) sample.hidden = sample.id !== id;
}

for (const step of steps) {
  step.addEventListener('click', () => showExample(step.dataset.example));
}
showExample('desktop');
document.querySelector('.demo').classList.add('interactive');
