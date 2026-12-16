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

function reply(data) {
  return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);
}
