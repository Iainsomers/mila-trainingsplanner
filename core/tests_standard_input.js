const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const window = {};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.js.html'), 'utf8'), {window});
const format = window.milaFormatStandardSegment;
const formatAlternative = window.milaFormatStandardAlternative;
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
const alt = {activity: 'XT', sets: '2', reps: '2', parts: [{distance: '15', zone: 'z2'}], pause: '90', setPause: '3', note: 'Relax'};
assert.equal(formatAlternative(alt), "XT (15' z2-90s z1-15' z2-3' z1-15' z2-90s z1-15' z2) ; Relax");
assert.equal(formatAlternative({...alt, activity: 'Elliptical', sets: '', pause: "2'"}),
             "Elliptical (2*15' z2 p2) sp3 ; Relax");
assert.equal(formatAlternative({...alt, activity: 'Elliptical', sets: '', reps: '', pause: '', setPause: "2'", note: ''}),
             "Elliptical (15' z2) sp2");
assert.equal(formatAlternative({...alt, activity: 'Elliptical', sets: '', reps: '3', parts: [{distance: "10'", zone: 'z3'}],
  pause: "2'", setPause: '', note: ''}), "Elliptical (3*10' z3 p2)");
assert.throws(() => formatAlternative({...alt, activity: ''}), /Select Cycling, XT or Elliptical/);
console.log('Standard Main input checks passed');

if (process.env.MILA_MOBILE_CHROME) {
  const {spawnSync} = require('node:child_process');
  const template = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.html'), 'utf8');
  const renderDialog = alternative => template
    .replace(/{% if (not )?alternative_input %}([\s\S]*?){% endif %}/g, (_, negated, block) => {
      const [yes, no = ''] = block.split('{% else %}');
      return alternative !== Boolean(negated) ? yes : no;
    })
    .replace(/{% for part in "234" %}([\s\S]*?){% endfor %}/, (_, extra) =>
      [...'234'].map(part => extra.replaceAll('{{ part }}', part)).join(''));
  const script = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_standard_input.js.html'), 'utf8');
  const colors = fs.readFileSync(path.join(__dirname, 'templates/core/partials/progressive_pill_colors.js.html'), 'utf8');
  const pace = fs.readFileSync(path.join(__dirname, 'templates/core/partials/slot_main_pace.js.html'), 'utf8')
    .replace('{% include "core/partials/slot_standard_input.js.html" %}', () => script);
  const fragment = `<div id="slotModal"><form><textarea name="core_text"></textarea><textarea name="alt_text"></textarea>
    <div class="compact-field"><button type="button" data-adjust-main-pace>Adjust speed</button>
    <input type="hidden" name="main_pace_adjustments" value="{}"><script id="main-pace-ranges" type="application/json">{}</script>
    <dialog><table><tbody data-pace-rows></tbody></table><div data-pace-t-labels></div>
    <button data-pace-cancel></button><button data-pace-apply></button></dialog>
    <button type="button" data-standard-input="core_text">Standard input</button>${renderDialog(false)}</div>
    <button type="button" data-standard-input="alt_text">Standard input</button>${renderDialog(true)}</form></div>`;
  const html = `<!doctype html><meta charset="utf-8"><style>
    .form-control { display:block; width:100%; box-sizing:border-box }
    .table { width:100%; border-collapse:collapse }
    </style>
    <div id="modal-container"></div>
    <span data-flex-segment data-alt-color-parts='[["2",600],["3",1800]]'>Elliptical</span>
    <script>window.addEventListener('error', event => { document.body.dataset.testError = event.message; });
      ${colors}\n${pace}
      document.querySelector('#modal-container').innerHTML = ${JSON.stringify(fragment).replaceAll('<', '\\u003c')};
      const form = document.querySelector('form');
      applyFlexProgressivePillColors();
      const altColor = getComputedStyle(document.querySelector('[data-alt-color-parts]')).backgroundImage;
      const pillColored = altColor.startsWith('linear-gradient(30deg,') &&
        altColor.includes('rgb(247, 198, 208) 25%') && altColor.includes('rgb(240, 111, 95) 25%');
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
      const main = 'Hills - 2*400m z3>z4 // 150m t3>t15';
      const mainApplied = form.elements.core_text.value === main && !dialog.open;
      form.querySelector('[data-standard-input="core_text"]').click();
      const mainPrefilled = title.value === 'Hills' && reps.value === '2' && zone.value === 'z3>z4';
      dialog.querySelector('[data-standard-cancel]').click();
      form.querySelector('[data-standard-input="alt_text"]').click();
      const alt = form.querySelector('[data-standard-dialog="alt_text"]');
      const altFirst = alt.querySelector('tbody');
      enter(altFirst.querySelector('[data-activity]'), 'Elliptical');
      enter(altFirst.querySelector('[data-distance]'), '15');
      enter(altFirst.querySelector('[data-zone]'), 'z2');
      enter(altFirst.querySelector('[data-set-pause]'), "2'");
      alt.querySelector('[data-standard-add]').click();
      const altSecond = alt.querySelectorAll('tbody')[1];
      enter(altSecond.querySelector('[data-activity]'), 'XT');
      enter(altSecond.querySelector('[data-distance]'), '90s');
      enter(altSecond.querySelector('[data-zone]'), 'z3>z4');
      enter(altSecond.querySelector('[data-reps]'), '3');
      enter(altSecond.querySelector('[data-pause]'), "2'");
      alt.querySelector('[data-standard-apply]').click();
      const altApplied = form.elements.alt_text.value === "Elliptical (15' z2) sp2 // XT (3*90s z3>z4 p2)" && !alt.open;
      const screenshot = "Elliptical (15' z1) // Elliptical (10' z2) sp2 // Elliptical (3*10' z3 p2)";
      form.elements.alt_text.value = screenshot + " // Free format (A // B)";
      form.querySelector('[data-standard-input="alt_text"]').click();
      const prefilled = alt.querySelectorAll('tbody');
      const altPrefilled = prefilled.length === 4 &&
        prefilled[0].querySelector('[data-activity]').value === 'Elliptical' &&
        prefilled[0].querySelector('[data-distance]').value === "15'" &&
        prefilled[1].querySelector('[data-set-pause]').value === '2' &&
        prefilled[2].querySelector('[data-reps]').value === '3' &&
        prefilled[2].querySelector('[data-pause]').value === '2' &&
        !prefilled[3].querySelector('[data-standard-raw-row]').hidden;
      enter(prefilled[2].querySelector('[data-reps]'), '4');
      alt.querySelector('[data-standard-apply]').click();
      const editPreserved = form.elements.alt_text.value === screenshot.replace("3*10'", "4*10'") + " // Free format (A // B)";
      document.body.dataset.testChecks = [fits, startsBlank, mainApplied, mainPrefilled, altApplied, altPrefilled, editPreserved].join(',');
      if (renderedFirst && fits && startsBlank && showsExtra && hidesExtra && rejectsNumber && clearsError && pink && blue &&
          zoneRange && tempoRange && mainApplied && pillColored && form.elements.core_text.value === main &&
          mainPrefilled && altApplied && altPrefilled && editPreserved && !alt.open) {
        document.body.dataset.layoutPassed = mobile ? 'mobile' : 'desktop';
      }
    </script>`;
  const {pathToFileURL} = require('node:url');
  const temp = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'mila-standard-input-'));
  const fixture = path.join(temp, 'planner.html');
  try {
    new vm.Script(html.slice(html.indexOf('<script>') + 8, html.lastIndexOf('</script>')));
    fs.writeFileSync(fixture, html);
    for (const [width, layout] of [[390, 'mobile'], [1440, 'desktop']]) {
      const result = spawnSync(process.env.MILA_MOBILE_CHROME, [
        '--headless', '--disable-gpu', '--no-first-run', '--window-size=' + width + ',844', '--dump-dom',
        pathToFileURL(fixture).href,
      ], {encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'ignore']});
      assert.equal(result.status, 0, 'Headless Chrome must exit successfully');
      const body = result.stdout.match(/<body[^>]*>/)?.[0];
      assert.ok(body?.includes('data-layout-passed="' + layout + '"'), 'The dialog must fit and apply the training on ' + layout + ': ' + body);
    }
  } finally {
    if (fs.existsSync(fixture)) fs.unlinkSync(fixture);
    fs.rmdirSync(temp);
  }
  console.log('Mobile and desktop layout interactions passed');
}
