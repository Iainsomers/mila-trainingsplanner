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
assert.throws(() => format({...block, parts: [{distance: '400', zone: '2'}]}), /Z2 or T1/);
assert.throws(() => format({...block, parts: [{distance: '400', zone: 'z3>t15'}]}), /Z2 or T1/);
assert.equal(format({...block, parts: [{distance: '400', zone: 'Z3 > Z4'}]}), '3*(2*400m z3>z4 p1) sp 3');
assert.equal(format({...block, parts: [{distance: '400', zone: 't3>t15'}]}), '3*(2*400m t3>t15 p1) sp 3');
assert.equal(format({...block, reps: '1', parts: [
  ...block.parts, {distance: '300', zone: 'z3'}, {distance: '200', zone: 'z4'}, {distance: '100', zone: 'z6'},
], note: 'Walk straight'}), '3*(400m z2-300m z3-200m z4-100m z6 p1) sp 3 Walk straight');
assert.throws(() => format({...block, reps: '0'}), /positive whole number/);
assert.throws(() => format({...block, parts: [{distance: '400', zone: ''}]}), /or T-label/);
console.log('Standard Main input checks passed');

if (process.env.MILA_MOBILE_CHROME) {
  const {spawnSync} = require('node:child_process');
  const template = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.html'), 'utf8');
  const dialog = template.replace(/{% for part in "234" %}([\s\S]*?){% endfor %}/, (_, extra) =>
    [...'234'].map(part => extra.replaceAll('{{ part }}', part)).join(''));
  const script = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.js.html'), 'utf8');
  const colors = fs.readFileSync(path.join(__dirname, 'templates/core/partials/progressive_pill_colors.js.html'), 'utf8');
  const pace = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_main_pace.js.html'), 'utf8')
    .replace('{% include "core/partials/slot_standard_input.js.html" %}', script);
  const fragment = `<div id="slotModal"><form><textarea name="core_text"></textarea>
    <div class="compact-field"><button type="button" data-adjust-main-pace>Adjust speed</button>
    <input type="hidden" name="main_pace_adjustments" value="{}"><script id="main-pace-ranges" type="application/json">{}</script>
    <dialog><table><tbody data-pace-rows></tbody></table><div data-pace-t-labels></div>
    <button data-pace-cancel></button><button data-pace-apply></button></dialog>
    <button type="button" data-standard-input>Standard input</button>${dialog}</div></form></div>`;
  const html = `<!doctype html><meta charset="utf-8"><style>
    .form-control { display:block; width:100%; box-sizing:border-box }
    .table { width:100%; border-collapse:collapse }
    </style>
    <div id="modal-container"></div>
    <script>${colors}\n${pace}
      document.querySelector('#modal-container').innerHTML = ${JSON.stringify(fragment).replaceAll('<', '\\u003c')};
      const form = document.querySelector('form');
      const renderedFirst = form.querySelector('[data-standard-segment] th').textContent === '1';
      window.milaInitMainPace(document.querySelector('#slotModal'));
      form.querySelector('[data-standard-input]').click();
      const dialog = form.querySelector('[data-standard-dialog]');
      const title = dialog.querySelector('[data-standard-title]');
      const first = dialog.querySelector('tbody');
      const reps = first.querySelector('[data-reps]');
      const extra = first.querySelector('[data-standard-extra]');
      const body = dialog.querySelector('.standard-input-body');
      const mobile = matchMedia('(max-width: 720px)').matches;
      const fits = dialog.getBoundingClientRect().right <= innerWidth && body.scrollWidth <= body.clientWidth &&
        getComputedStyle(first.rows[0]).display === (mobile ? 'grid' : 'table-row');
      const startsBlank = dialog.querySelectorAll('tbody').length === 1 &&
        !title.value && [...first.querySelectorAll('input, textarea')].every(field => !field.value && !field.placeholder) && extra.hidden;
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
      enter(zone, '2');
      const error = zone.nextElementSibling;
      const rejectsNumber = !error.hidden && getComputedStyle(error).color === 'rgb(180, 35, 24)' &&
        zone.getAttribute('aria-invalid') === 'true' && dialog.querySelector('[data-standard-apply]').disabled;
      enter(zone, 'z2');
      const pink = getComputedStyle(zone).backgroundColor === 'rgb(247, 198, 208)';
      const clearsError = error.hidden && !dialog.querySelector('[data-standard-apply]').disabled;
      enter(zone, 'z3>z4');
      const zoneBackground = getComputedStyle(zone).backgroundImage;
      const zoneRange = zoneBackground.startsWith('linear-gradient(30deg,') &&
        zoneBackground.includes('rgb(240, 111, 95) 0%, rgb(240, 111, 95) 50%') &&
        zoneBackground.includes('rgb(191, 231, 191) 50%, rgb(191, 231, 191) 100%');
      dialog.querySelector('[data-standard-add]').click();
      const second = dialog.querySelectorAll('tbody')[1];
      enter(second.querySelector('[data-distance]'), '150');
      const tempo = second.querySelector('[data-zone]');
      enter(tempo, 't1');
      const blue = getComputedStyle(tempo).backgroundColor === 'rgb(183, 215, 255)';
      enter(tempo, 't3>t15');
      const tempoRange = getComputedStyle(tempo).backgroundImage.includes('rgb(191, 231, 191)') &&
        getComputedStyle(tempo).backgroundImage.includes('rgb(183, 215, 255)');
      enter(title, 'Hills');
      dialog.querySelector('[data-standard-apply]').click();
      if (renderedFirst && fits && startsBlank && showsExtra && hidesExtra && rejectsNumber && clearsError && pink && blue &&
          zoneRange && tempoRange && form.elements.core_text.value === 'Hills - 2*400m z3>z4 // 150m t3>t15' && !dialog.open) {
        document.body.dataset.layoutPassed = mobile ? 'mobile' : 'desktop';
      }
    </script>`;
  const {pathToFileURL} = require('node:url');
  const temp = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'mila-standard-input-'));
  const fixture = path.join(temp, 'planner.html');
  try {
    fs.writeFileSync(fixture, html);
    for (const [width, layout] of [[390, 'mobile'], [1440, 'desktop']]) {
      const result = spawnSync(process.env.MILA_MOBILE_CHROME, [
        '--headless', '--disable-gpu', '--no-first-run', '--window-size=' + width + ',844', '--dump-dom',
        pathToFileURL(fixture).href,
      ], {encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'ignore']});
      assert.equal(result.status, 0, 'Headless Chrome must exit successfully');
      assert.ok(result.stdout.includes('<body data-layout-passed="' + layout + '">'), 'The dialog must fit and apply the training on ' + layout);
    }
  } finally {
    if (fs.existsSync(fixture)) fs.unlinkSync(fixture);
    fs.rmdirSync(temp);
  }
  console.log('Mobile and desktop layout interactions passed');
}
