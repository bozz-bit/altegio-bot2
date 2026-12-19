/**
 * Запись дневной статистики контролера в Google Таблицы от имени владельца.
 *
 * Бот присылает: таблица, лист, дата, столбец и 7 чисел блока мастера.
 * Скрипт пишет ТОЛЬКО эти 7 ячеек и только если:
 *  - секрет совпал (Свойства проекта → BOT_SECRET);
 *  - строка с этой датой в столбце A одна;
 *  - блок мастера найден (см. locateBlock: по прежнему заголовку или по имени мастера в строке 1),
 *    а в строке 4 над ним стоит «Кол-во клиентов»;
 *  - ни в одной из 7 ячеек нет формулы.
 * Иначе ничего не меняет и возвращает причину.
 *
 * Запись kind = 'admins' (владелец 17.12.2026): одна ячейка графы «Админы» —
 * сумма предоплат админов за день. Столбец ищется по заголовку «Админы» в строках 1–5
 * (ровно один), строка — по дате; пишется число; при 0 ячейка не меняется. Формулы не трогает.
 *
 * Запись kind = 'read_revenue' (владелец 18.12.2026): только чтение. Возвращает значение графы
 * «Выручка со всех клиентов» (заголовок в строках 1–5, ровно один) в строке даты — для утренней
 * сверки с выручкой в Altegio. Ничего не пишет.
 */
function doPost(e) {
  var body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return reply({ ok: false, error: 'неверный запрос' });
  }
  var secret = PropertiesService.getScriptProperties().getProperty('BOT_SECRET');
  if (!secret || body.secret !== secret) {
    return reply({ ok: false, error: 'неверный секрет' });
  }
  var lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    var books = {};
    var results = (body.entries || []).map(function (entry) { return writeEntry(entry, books); });
    SpreadsheetApp.flush();
    return reply({ ok: true, results: results });
  } finally {
    lock.releaseLock();
  }
}

function writeEntry(x, books) {
  if (x && x.kind === 'admins') return writeAdmins(x, books);
  if (x && x.kind === 'read_revenue') return readRevenue(x, books);
  try {
    if (!x || !x.spreadsheet || !x.sheet || !x.date || !(x.column > 1) || !(x.label_column > 1)
        || !Array.isArray(x.values) || x.values.length !== 7
        || x.values.some(function (v) { return typeof v !== 'number' || !isFinite(v) || v < 0; })) {
      return { ok: false, error: 'неполные данные' };
    }
    var book = books[x.spreadsheet] || (books[x.spreadsheet] = SpreadsheetApp.openById(x.spreadsheet));
    var sheet = book.getSheetByName(x.sheet);
    if (!sheet) return { ok: false, error: 'нет листа «' + x.sheet + '»' };
    var offset = x.column - x.label_column;
    var found = locateBlock(sheet, x, offset);
    if (found.error) return { ok: false, error: found.error };
    x.column = found.column + offset;
    var dates = sheet.getRange(1, 1, sheet.getLastRow(), 1).getDisplayValues();
    var rows = [];
    for (var i = 0; i < dates.length; i++) {
      if (String(dates[i][0]).trim() === x.date) rows.push(i + 1);
    }
    if (rows.length !== 1) return { ok: false, error: 'строка «' + x.date + '» найдена ' + rows.length + ' раз' };
    var range = sheet.getRange(rows[0], x.column, 1, 7);
    if (range.getFormulas()[0].some(function (f) { return f; })) {
      return { ok: false, error: 'в ячейках есть формулы — не перезаписываю' };
    }
    var before = range.getValues()[0];
    range.setValues([x.values]);
    return { ok: true, row: rows[0], before: before, label_column: found.column, label: found.label };
  } catch (err) {
    return { ok: false, error: String(err).slice(0, 200) };
  }
}

/**
 * Блок мастера (владелец 18.12.2026): таблицу правят многие, поэтому блок ищется так —
 *  1) над прежним столбцом прежний заголовок;
 *  2) среди блоков, чей заголовок в строке 1 содержит одно из имён x.keys
 *     (регистр, ё/е и похожие латинские буквы не важны), — прежний столбец;
 *  3) ровно один блок с прежним заголовком (вставили столбец);
 *  4) ровно один блок с именем мастера.
 * Блок = в строке 4 «Кол-во клиентов» и в начале, и через offset (повторные клиенты).
 * Иначе ничего не пишет и называет причину.
 */
function locateBlock(sheet, x, offset) {
  var width = sheet.getLastColumn();
  var head = sheet.getRange(1, 1, 4, width).getDisplayValues();
  var label = String(x.label || '').trim();
  function isBlock(c) {  // c: 1-based
    return c + offset <= width
      && String(head[3][c - 1]).trim() === 'Кол-во клиентов'
      && String(head[3][c - 1 + offset]).trim() === 'Кол-во клиентов';
  }
  function title(c) { return String(head[0][c - 1]).trim(); }
  if (x.label_column <= width && isBlock(x.label_column) && title(x.label_column) === label) {
    return { column: x.label_column, label: label };
  }
  var keys = (x.keys || []).map(normName).filter(function (k) { return k; });
  var byKey = [], byLabel = [];
  for (var c = 1; c <= width; c++) {
    if (!title(c) || !isBlock(c)) continue;
    var t = normName(title(c));
    if (keys.some(function (k) { return t.indexOf(k) >= 0; })) byKey.push(c);
    if (title(c) === label) byLabel.push(c);
  }
  var pick = byKey.indexOf(x.label_column) >= 0 ? x.label_column
    : byLabel.length === 1 ? byLabel[0]
    : byKey.length === 1 ? byKey[0] : 0;
  if (pick) return { column: pick, label: title(pick) };
  if (!byKey.length) {
    return { error: 'блок «' + label + '» не найден: в заголовках строки 1 нет имени ' + (x.keys || []).join(' / ') };
  }
  return { error: 'имя ' + (x.keys || []).join(' / ') + ' есть в нескольких блоках: '
    + byKey.map(function (c) { return '«' + title(c) + '»'; }).join(', ') };
}

function normName(s) {
  var latin = { a: 'а', b: 'в', c: 'с', e: 'е', h: 'н', k: 'к', m: 'м', o: 'о', p: 'р', t: 'т', x: 'х', y: 'у', '3': 'з' };
  return String(s || '').toLowerCase().replace(/ё/g, 'е').replace(/[abcehkmoptxy3]/g, function (ch) { return latin[ch]; });
}

function findDateRow(sheet, date) {
  var dates = sheet.getRange(1, 1, sheet.getLastRow(), 1).getDisplayValues();
  var rows = [];
  for (var i = 0; i < dates.length; i++) {
    if (String(dates[i][0]).trim() === date) rows.push(i + 1);
  }
  return rows;
}

function writeAdmins(x, books) {
  try {
    if (!x.spreadsheet || !x.sheet || !x.date || typeof x.value !== 'number' || !isFinite(x.value) || x.value < 0) {
      return { ok: false, error: 'неполные данные' };
    }
    var book = books[x.spreadsheet] || (books[x.spreadsheet] = SpreadsheetApp.openById(x.spreadsheet));
    var sheet = book.getSheetByName(x.sheet);
    if (!sheet) return { ok: false, error: 'нет листа «' + x.sheet + '»' };
    var head = sheet.getRange(1, 1, 5, sheet.getLastColumn()).getDisplayValues();
    var columns = [];
    for (var r = 0; r < head.length; r++) {
      for (var c = 0; c < head[r].length; c++) {
        if (String(head[r][c]).trim() === 'Админы') columns.push(c + 1);
      }
    }
    if (columns.length !== 1) return { ok: false, error: 'заголовок «Админы» найден ' + columns.length + ' раз' };
    var rows = findDateRow(sheet, x.date);
    if (rows.length !== 1) return { ok: false, error: 'строка «' + x.date + '» найдена ' + rows.length + ' раз' };
    var cell = sheet.getRange(rows[0], columns[0]);
    if (cell.getFormula()) return { ok: false, error: 'в ячейке «Админы» формула — не перезаписываю' };
    var before = cell.getValue();
    if (x.value > 0) cell.setValue(x.value);  // 0: hand-entered values stay as they are
    return { ok: true, row: rows[0], column: columns[0], before: [before] };
  } catch (err) {
    return { ok: false, error: String(err).slice(0, 200) };
  }
}

function findHeader(sheet, title) {
  var head = sheet.getRange(1, 1, 5, sheet.getLastColumn()).getDisplayValues();
  var columns = [];
  for (var r = 0; r < head.length; r++) {
    for (var c = 0; c < head[r].length; c++) {
      if (String(head[r][c]).replace(/\s+/g, ' ').trim() === title) columns.push(c + 1);
    }
  }
  return columns;
}

function readRevenue(x, books) {
  try {
    if (!x.spreadsheet || !x.sheet || !x.date) return { ok: false, error: 'неполные данные' };
    var book = books[x.spreadsheet] || (books[x.spreadsheet] = SpreadsheetApp.openById(x.spreadsheet));
    var sheet = book.getSheetByName(x.sheet);
    if (!sheet) return { ok: false, error: 'нет листа «' + x.sheet + '»' };
    var columns = findHeader(sheet, 'Выручка со всех клиентов');
    if (columns.length !== 1) return { ok: false, error: 'заголовок «Выручка со всех клиентов» найден ' + columns.length + ' раз' };
    var rows = findDateRow(sheet, x.date);
    if (rows.length !== 1) return { ok: false, error: 'строка «' + x.date + '» найдена ' + rows.length + ' раз' };
    return { ok: true, row: rows[0], column: columns[0], value: sheet.getRange(rows[0], columns[0]).getValue() };
  } catch (err) {
    return { ok: false, error: String(err).slice(0, 200) };
  }
}

function reply(data) {
  return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);
}
