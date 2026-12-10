const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const window = {};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.js.html'), 'utf8'), {window});
const format = window.milaFormatStandardSegment;
const block = {sets: '3', reps: '2', parts: [{distance: '400', zone: 'z2'}], pause: '1', setPause: '3', note: ''};
assert.equal(format(block), '3*(2*400m z2 p1) sp 3');
assert.equal(format({...block, sets: '', reps: '', pause: '', setPause: ''}), '400m z2');
assert.equal(format({...block, reps: '1', parts: [
  ...block.parts, {distance: '300', zone: 'z3'}, {distance: '200', zone: 'z4'}, {distance: '100', zone: 'z6'},
], note: 'Walk straight'}), '3*(400m z2-300m z3-200m z4-100m z6 p1) sp 3 Walk straight');
assert.throws(() => format({...block, reps: '0'}), /positive whole number/);
assert.throws(() => format({...block, parts: [{distance: '400', zone: ''}]}), /zone or T-label/);
console.log('Standard Main input checks passed');

if (process.env.MILA_MOBILE_CHROME) {
  const {spawnSync} = require('node:child_process');
  const template = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.html'), 'utf8');
  const dialog = template.replace(/{% for part in "234" %}([\s\S]*?){% endfor %}/, (_, extra) =>
    [...'234'].map(part => extra.replaceAll('{{ part }}', part)).join(''));
  const script = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.js.html'), 'utf8');
  const colors = fs.readFileSync(path.join(__dirname, 'templates/core/partials/progressive_pill_colors.js.html'), 'utf8');
  const html = `<!doctype html><meta charset="utf-8"><style>.table-responsive{overflow-x:auto}</style>
    <form><textarea name="core_text"></textarea><button type="button" data-standard-input>Standard input</button>${dialog}</form>
    <script>${colors}\n${script}
      const form = document.querySelector('form');
      window.milaInitStandardInput(form);
      form.querySelector('[data-standard-input]').click();
      const dialog = form.querySelector('dialog');
      const first = dialog.querySelector('tbody');
      const reps = first.querySelector('[data-reps]');
      const extra = first.querySelector('[data-standard-extra]');
      const scroller = dialog.querySelector('.table-responsive');
      const fits = dialog.getBoundingClientRect().right <= innerWidth && scroller.scrollWidth > scroller.clientWidth;
      const startsBlank = dialog.querySelectorAll('tbody').length === 1 &&
        [...first.querySelectorAll('input, textarea')].every(field => !field.value && !field.placeholder) && extra.hidden;
      reps.value = '1';
      reps.dispatchEvent(new Event('input', {bubbles:true}));
      const showsExtra = !extra.hidden;
      reps.value = '2';
      reps.dispatchEvent(new Event('input', {bubbles:true}));
      const hidesExtra = extra.hidden;
      first.querySelector('[data-distance]').value = '400';
      function enter(field, value) {
        field.value = value;
        field.dispatchEvent(new Event('input', {bubbles:true}));
      }
      const zone = first.querySelector('[data-zone]');
      enter(zone, 'z2');
      const pink = zone.style.backgroundColor === 'rgb(247, 198, 208)';
      dialog.querySelector('[data-standard-add]').click();
      const second = dialog.querySelectorAll('tbody')[1];
      enter(second.querySelector('[data-distance]'), '150');
      const tempo = second.querySelector('[data-zone]');
      enter(tempo, 'T8');
      const blue = tempo.style.backgroundColor === 'rgb(183, 215, 255)';
      dialog.querySelector('[data-standard-apply]').click();
      if (fits && startsBlank && showsExtra && hidesExtra && pink && blue &&
          form.elements.core_text.value === '2*400m z2 // 150m t8' && !dialog.open) {
        document.body.dataset.mobilePassed = 'yes';
      }
    </script>`;
  const result = spawnSync(process.env.MILA_MOBILE_CHROME, [
    '--headless', '--disable-gpu', '--no-first-run', '--window-size=390,844', '--dump-dom',
    'data:text/html;base64,' + Buffer.from(html).toString('base64'),
  ], {encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'ignore']});
  assert.equal(result.status, 0, 'Headless Chrome must exit successfully');
  assert.ok(result.stdout.includes('<body data-mobile-passed="yes">'), 'The dialog must fit and apply the training at a narrow viewport');
  console.log('Narrow viewport interaction passed');
}
