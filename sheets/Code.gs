/**
 * Запись дневной статистики контролера в Google Таблицы от имени владельца.
 *
 * Бот присылает: таблица, лист, дата, столбец и 7 чисел блока мастера.
 * Скрипт пишет ТОЛЬКО эти 7 ячеек и только если:
 *  - секрет совпал (Свойства проекта → BOT_SECRET);
 *  - строка с этой датой в столбце A одна;
 *  - в строке 1 над блоком стоит ожидаемый мастер, а в строке 4 — «Кол-во клиентов»;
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
    var label = String(sheet.getRange(1, x.label_column).getDisplayValue()).trim();
    if (label !== String(x.label).trim()) {
      return { ok: false, error: 'над столбцом ' + x.label_column + ' стоит «' + label + '», а не «' + x.label + '»' };
    }
    if (String(sheet.getRange(4, x.column).getDisplayValue()).trim() !== 'Кол-во клиентов') {
      return { ok: false, error: 'столбец ' + x.column + ' не начинает блок «Кол-во клиентов»' };
    }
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
    return { ok: true, row: rows[0], before: before };
  } catch (err) {
    return { ok: false, error: String(err).slice(0, 200) };
  }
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
