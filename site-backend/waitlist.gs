/**
 * Oculiz waitlist → Google Sheet (version 2: name and Windows / Mac).
 *
 * Sign-ups arrive from Oculiz's own server (the website posts there; the
 * server forwards each new sign-up here), so the website itself never talks
 * to Google.
 *
 * To install or update: open the sheet → Extensions → Apps Script, replace
 * everything with this file, Save, run setup() once (it upgrades an existing
 * sheet in place and rebuilds the Dashboard), then Deploy → Manage
 * deployments → Edit (pencil) → Version: New version → Deploy. Editing the
 * existing deployment keeps the same /exec URL, so nothing else changes.
 *
 * Each sign-up is one row in "Waitlist": when, name, email, which computer
 * they want Oculiz for (Windows / Mac / Both), city/region/country, where they
 * came from (X, Instagram, LinkedIn, Google, …), their device, which form, the
 * page that linked them and the campaign. The same email twice (Gmail dots and
 * +tags ignored) isn't added again; their latest name and platform choice are
 * kept. The "Dashboard" sheet updates by itself with every sign-up.
 * File → Download → Microsoft Excel gives an .xlsx copy any time.
 */

var SHEET_NAME = 'Waitlist';
var HEADERS = ['Joined', 'Name', 'Email', 'Wants it for', 'City', 'Region', 'Country', 'Came via', 'Device', 'Form',
  'Came from', 'Campaign', 'Visitor time zone'];
// Column numbers (1-based) used below.
var COL = { JOINED: 1, NAME: 2, EMAIL: 3, WANTS: 4 };
var DISPOSABLE = ['mailinator.com', 'guerrillamail.com', 'guerrillamail.net', '10minutemail.com', 'tempmail.com', 'temp-mail.org',
  'yopmail.com', 'trashmail.com', 'sharklasers.com', 'getnada.com', 'throwawaymail.com', 'maildrop.cc', 'dispostable.com', 'fakeinbox.com'];
var TIME_ZONE = 'Asia/Kolkata';
// The Google Sheet this writes to (the long id in its URL). Leave '' if the
// script is attached to the sheet itself (Extensions → Apps Script).
var SPREADSHEET_ID = '1iWOa62of7y0znNBegRE6f_vKZ_syE8SnD3SGy-O7XWk';
var GREEN = '#0e9e6f', MINT = '#e8f8f1', INK = '#0b1f18', GREY = '#5f6f6a';
var WANTS = { windows: 'Windows', mac: 'Mac', both: 'Both' };

/* ------------------------------------------------------------------ the web app */

function doPost(e) {
  try {
    var body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    if (body.website) return reply({ ok: true, created: true }); // honeypot: bots fill hidden fields

    var email = String(body.email || '').trim();
    if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      return reply({ ok: false, detail: 'Enter a valid email so we can send your invite.' });
    }
    var domain = email.split('@').pop().toLowerCase();
    if (DISPOSABLE.indexOf(domain) >= 0) return reply({ ok: false, detail: 'Please use a permanent email address.' });
    var name = String(body.name || '').replace(/\s+/g, ' ').trim();
    var wants = WANTS[String(body.os || '').toLowerCase()] || (body.os ? clip(body.os, 20) : '');

    var lock = LockService.getScriptLock();
    lock.waitLock(20000);
    try {
      var sheet = sheetFor();
      var key = normalize(email);
      var last = sheet.getLastRow();
      if (last > 1) {
        var existing = sheet.getRange(2, COL.EMAIL, last - 1, 1).getValues();
        for (var i = 0; i < existing.length; i++) {
          if (normalize(existing[i][0]) === key) {
            // Joined before: keep their latest name and platform choice.
            if (name) sheet.getRange(i + 2, COL.NAME).setValue(clip(name, 80));
            if (wants) sheet.getRange(i + 2, COL.WANTS).setValue(wants);
            return reply({ ok: true, created: false });
          }
        }
      }
      var loc = body.location || {};
      sheet.appendRow([
        new Date(),
        clip(name, 80),
        email,
        wants,
        clip(loc.city, 80), clip(loc.region, 80), clip(loc.country, 80),
        clip(body.platform, 40), clip(body.device, 60),
        body.source === 'cta' ? 'Bottom of page' : body.source === 'hero' ? 'Top of page' : clip(body.source, 30),
        clip(body.referrer, 200), clip(body.campaign, 100), clip(loc.timezone, 60),
      ]);
    } finally {
      lock.releaseLock();
    }
    return reply({ ok: true, created: true });
  } catch (err) {
    return reply({ ok: false, detail: 'Something went wrong. Please try again.' });
  }
}

/** Opening the /exec URL in a browser shows this: a quick "is it working?" check. */
function doGet() {
  return reply({ ok: true, service: 'oculiz-waitlist', version: 2, rows: Math.max(0, sheetFor().getLastRow() - 1) });
}

function sheetFor() {
  var ss = book();
  var sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    var first = ss.getSheets()[0];
    sheet = ss.getSheets().length === 1 && first.getLastRow() === 0 && first.getName() !== 'Dashboard'
      ? first.setName(SHEET_NAME)
      : ss.insertSheet(SHEET_NAME);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
    sheet.getRange(1, 1, 1, HEADERS.length).setFontWeight('bold').setFontColor('#ffffff').setBackground(GREEN);
    sheet.setFrozenRows(1);
    sheet.getRange('A:A').setNumberFormat('dd mmm yyyy, hh:mm');
    setWidths(sheet);
  } else if (migrateLayout(sheet)) {
    buildDashboard();
  }
  return sheet;
}

/**
 * Version 1 sheets had no Name or "Wants it for" column and called the
 * traffic source "Platform". Upgrade them in place (rows stay as they are;
 * older sign-ups just have those two cells empty). Returns true if it changed
 * anything.
 */
function migrateLayout(sheet) {
  var width = Math.max(1, sheet.getLastColumn());
  var head = sheet.getRange(1, 1, 1, width).getValues()[0];
  var changed = false;
  if (head[1] === 'Email') {
    sheet.insertColumnBefore(2);
    sheet.getRange(1, 2).setValue('Name');
    sheet.insertColumnAfter(3);
    sheet.getRange(1, 4).setValue('Wants it for');
    changed = true;
  }
  if (sheet.getRange(1, 8).getValue() === 'Platform') {
    sheet.getRange(1, 8).setValue('Came via');
    changed = true;
  }
  if (changed) {
    sheet.getRange(1, 1, 1, HEADERS.length).setFontWeight('bold').setFontColor('#ffffff').setBackground(GREEN);
    setWidths(sheet);
  }
  return changed;
}

function setWidths(sheet) {
  var widths = [150, 160, 240, 110, 120, 120, 120, 110, 160, 120, 240, 140, 150];
  for (var c = 0; c < widths.length; c++) sheet.setColumnWidth(c + 1, widths[c]);
}

function book() {
  return SPREADSHEET_ID ? SpreadsheetApp.openById(SPREADSHEET_ID) : SpreadsheetApp.getActiveSpreadsheet();
}

function normalize(email) {
  email = String(email || '').trim().toLowerCase();
  var at = email.lastIndexOf('@');
  if (at < 0) return email;
  var local = email.slice(0, at).split('+')[0];
  var domain = email.slice(at + 1);
  if (domain === 'gmail.com' || domain === 'googlemail.com') {
    local = local.replace(/\./g, '');
    domain = 'gmail.com';
  }
  return local + '@' + domain;
}

function clip(v, n) {
  if (v === undefined || v === null) return '';
  var s = String(v);
  // A leading = + - @ would make the sheet treat it as a formula.
  if (/^[=+\-@]/.test(s)) s = "'" + s;
  return s.slice(0, n);
}

function reply(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

/* ------------------------------------------------------------------ setup + dashboard */

function setup() {
  var ss = book();
  ss.rename('Oculiz Waitlist');
  ss.setSpreadsheetTimeZone(TIME_ZONE);
  var data = sheetFor();
  migrateLayout(data);
  styleData(data);
  buildDashboard();
  var fresh = book();
  fresh.setActiveSheet(fresh.getSheetByName('Dashboard'));
  fresh.moveActiveSheet(1);
}

function styleData(sheet) {
  sheet.setTabColor(GREEN);
  sheet.setRowHeight(1, 32);
  sheet.setFrozenRows(1);
  sheet.getBandings().forEach(function (b) { b.remove(); });
  var rows = Math.max(sheet.getMaxRows(), 1000);
  if (sheet.getMaxRows() < rows) sheet.insertRowsAfter(sheet.getMaxRows(), rows - sheet.getMaxRows());
  if (sheet.getMaxColumns() < HEADERS.length) sheet.insertColumnsAfter(sheet.getMaxColumns(), HEADERS.length - sheet.getMaxColumns());
  sheet.getRange(1, 1, rows, HEADERS.length)
    .applyRowBanding(SpreadsheetApp.BandingTheme.GREEN, true, false)
    .setHeaderRowColor(GREEN).setFirstRowColor('#ffffff').setSecondRowColor(MINT);
  sheet.getRange(1, 1, 1, HEADERS.length).setFontWeight('bold').setFontColor('#ffffff').setVerticalAlignment('middle');
  sheet.getRange(2, 1, rows - 1, 1).setNumberFormat('dd mmm yyyy, hh:mm');
  var f = sheet.getFilter();
  if (f) f.remove();
  sheet.getRange(1, 1, rows, HEADERS.length).createFilter();

  // "Wants it for" as coloured chips.
  var wants = sheet.getRange(2, COL.WANTS, rows - 1, 1);
  var rule = function (text, bg, fg) {
    return SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo(text).setBackground(bg).setFontColor(fg).setBold(true)
      .setRanges([wants]).build();
  };
  var others = sheet.getConditionalFormatRules().filter(function (r) {
    return !r.getRanges().some(function (g) { return g.getColumn() === COL.WANTS; });
  });
  sheet.setConditionalFormatRules(others.concat([
    rule('Windows', '#e3efff', '#1a4f9c'), rule('Mac', '#eeeeee', '#2b2b2b'), rule('Both', MINT, GREEN),
  ]));
  wants.setHorizontalAlignment('center');
}

/** QUERY formula text: "count of sign-ups by <col>", largest first. */
function groupQuery(col, label, limit) {
  return '=IFERROR(QUERY(Waitlist!A2:M,"select ' + col + ', count(C) where C is not null and ' + col +
    " <> '' group by " + col + ' order by count(C) desc limit ' + (limit || 10) +
    " label " + col + " '" + label + "', count(C) 'Sign-ups'\",0),\"No sign-ups yet\")";
}

function tile(d, row, col, label, formula, big) {
  d.getRange(row, col).setValue(label).setFontSize(8).setFontColor(GREY).setFontWeight('bold');
  d.getRange(row + 1, col).setFormula(formula).setFontSize(big ? 22 : 13).setFontWeight('bold').setFontColor(GREEN)
    .setHorizontalAlignment('left');
}

function tileBand(d, row, count) {
  var r = d.getRange(row, 2, 2, count);
  r.setBackground(MINT).setVerticalAlignment('middle');
  r.setBorder(true, true, true, true, true, false, '#ffffff', SpreadsheetApp.BorderStyle.SOLID_THICK);
  d.setRowHeight(row, 26);
  d.setRowHeight(row + 1, 46);
}

function section(d, cell, title, formula) {
  var r = d.getRange(cell);
  r.setValue(title).setFontWeight('bold').setFontSize(12);
  var q = d.getRange(r.getRow() + 1, r.getColumn());
  q.setFormula(formula);
  d.getRange(r.getRow() + 1, r.getColumn(), 1, 4).setFontWeight('bold').setFontColor(GREY).setFontSize(9);
}

function buildDashboard() {
  // Always a fresh handle: an older one can still list a Dashboard tab that
  // was already replaced ("Sheet … not found").
  SpreadsheetApp.flush();
  var ss = book();
  var old = ss.getSheetByName('Dashboard');
  if (old) ss.deleteSheet(old);
  var d = ss.insertSheet('Dashboard', 0);
  d.setTabColor(INK);
  d.setHiddenGridlines(true);
  d.getRange('A:P').setFontFamily('Inter').setFontColor(INK);
  d.setColumnWidth(1, 24);
  var widths = [130, 150, 200, 130, 125, 125, 125, 125, 125];
  for (var c = 0; c < widths.length; c++) d.setColumnWidth(c + 2, widths[c]);
  d.setColumnWidth(11, 24);

  // Title
  d.getRange('B2').setValue('Oculiz waitlist').setFontSize(24).setFontWeight('bold');
  d.getRange('B3').setFormula('="Live · updates with every sign-up · India time · last refreshed "&TEXT(NOW(),"dd mmm, hh:mm")')
    .setFontColor(GREY).setFontSize(10);

  var W = 'Waitlist!';
  var D = W + 'D2:D';
  // Growth
  var growth = [
    ['TOTAL SIGN-UPS', '=COUNTA(' + W + 'C2:C)', true],
    ['TODAY', '=COUNTIFS(' + W + 'A2:A,">="&TODAY(),' + W + 'A2:A,"<"&TODAY()+1)', true],
    ['LAST 7 DAYS', '=COUNTIFS(' + W + 'A2:A,">="&TODAY()-6)', true],
    ['LAST 30 DAYS', '=COUNTIFS(' + W + 'A2:A,">="&TODAY()-29)', true],
    ['THIS WEEK VS LAST', '=IFERROR(TEXT(COUNTIFS(' + W + 'A2:A,">="&TODAY()-6)/COUNTIFS(' + W + 'A2:A,">="&TODAY()-13,' + W + 'A2:A,"<"&TODAY()-6)-1,"+0%;-0%"),"—")', false],
    ['COUNTRIES', '=IFERROR(COUNTUNIQUE(FILTER(' + W + 'G2:G,' + W + 'G2:G<>"")),0)', true],
    ['TOP SOURCE', '=IFERROR(INDEX(QUERY(' + W + "H2:H,\"select H, count(H) where H <> '' group by H order by count(H) desc limit 1 label H '', count(H) ''\",0),1,1),\"—\")", false],
    ['BUSIEST DAY', '=IFERROR(TEXT(INDEX(SORT(QUERY(' + W + "A2:C,\"select toDate(A), count(C) where C is not null group by toDate(A) label toDate(A) '', count(C) ''\",0),2,FALSE),1,1),\"dd mmm\"),\"—\")", false],
  ];
  growth.forEach(function (k, i) { tile(d, 5, 2 + i, k[0], k[1], k[2]); });
  tileBand(d, 5, growth.length);

  // Windows vs Mac
  var said = 'COUNTIF(' + D + ',"?*")';
  var platform = [
    ['WINDOWS ONLY', '=COUNTIF(' + D + ',"Windows")', true],
    ['MAC ONLY', '=COUNTIF(' + D + ',"Mac")', true],
    ['BOTH', '=COUNTIF(' + D + ',"Both")', true],
    ['WANT WINDOWS', '=IFERROR(TEXT((COUNTIF(' + D + ',"Windows")+COUNTIF(' + D + ',"Both"))/' + said + ',"0%"),"—")', true],
    ['WANT MAC', '=IFERROR(TEXT((COUNTIF(' + D + ',"Mac")+COUNTIF(' + D + ',"Both"))/' + said + ',"0%"),"—")', true],
    ['MAC, LAST 7 DAYS', '=COUNTIFS(' + W + 'A2:A,">="&TODAY()-6,' + D + ',"Mac")+COUNTIFS(' + W + 'A2:A,">="&TODAY()-6,' + D + ',"Both")', true],
    ['SIGNED UP ON A PHONE', '=IFERROR(TEXT(COUNTIFS(' + W + 'I2:I,"*phone*")/COUNTA(' + W + 'C2:C),"0%"),"—")', false],
  ];
  d.getRange('B8').setValue('Windows vs Mac').setFontWeight('bold').setFontSize(12);
  platform.forEach(function (k, i) { tile(d, 9, 2 + i, k[0], k[1], k[2]); });
  tileBand(d, 9, platform.length);

  // Tables
  section(d, 'B13', 'Windows vs Mac', groupQuery('D', 'Wants it for', 5));
  section(d, 'E13', 'By country', groupQuery('G', 'Country'));
  section(d, 'H13', 'Came via', groupQuery('H', 'Came via'));
  section(d, 'B27', 'Windows vs Mac by country',
    '=IFERROR(QUERY(Waitlist!A2:M,"select G, count(C) where C is not null and G <> \'\' and D <> \'\' group by G pivot D limit 12 label G \'Country\'",0),"No sign-ups yet")');
  section(d, 'G27', 'Top cities',
    '=IFERROR(QUERY(Waitlist!A2:M,"select E, G, count(C) where C is not null and E <> \'\' group by E, G order by count(C) desc limit 10 label E \'City\', G \'Country\', count(C) \'Sign-ups\'",0),"No sign-ups yet")');
  section(d, 'B41', 'Latest sign-ups',
    '=IFERROR(QUERY(Waitlist!A2:D,"select A, B, C, D where C is not null order by A desc limit 10 label A \'Joined\', B \'Name\', C \'Email\', D \'Wants it for\'",0),"No sign-ups yet")');
  d.getRange('B43:B52').setNumberFormat('dd mmm, hh:mm');
  section(d, 'G41', 'By device', groupQuery('I', 'Device', 8));
  section(d, 'I41', 'Which form', groupQuery('J', 'Form', 5));
  section(d, 'B55', 'Campaigns', groupQuery('L', 'Campaign', 8));
  section(d, 'E55', 'Linked from', groupQuery('K', 'Page', 8));

  // Daily series that feeds the charts (columns M:Q, last 30 days)
  d.getRange('M3').setValue('Chart data (last 30 days)').setFontColor(GREY).setFontSize(9);
  d.getRange('M4:Q4').setValues([['Day', 'New', 'Total', 'Windows', 'Mac']]).setFontWeight('bold');
  d.getRange('M5').setFormula('=SEQUENCE(30,1,TODAY()-29,1)');
  d.getRange('N5').setFormula('=BYROW(M5:M34,LAMBDA(x,COUNTIFS(' + W + 'A2:A,">="&x,' + W + 'A2:A,"<"&(x+1))))');
  d.getRange('O5').setFormula('=BYROW(M5:M34,LAMBDA(x,COUNTIFS(' + W + 'A2:A,"<"&(x+1))))');
  d.getRange('P5').setFormula('=BYROW(M5:M34,LAMBDA(x,COUNTIFS(' + W + 'A2:A,">="&x,' + W + 'A2:A,"<"&(x+1),' + D + ',"Windows")+COUNTIFS(' + W + 'A2:A,">="&x,' + W + 'A2:A,"<"&(x+1),' + D + ',"Both")))');
  d.getRange('Q5').setFormula('=BYROW(M5:M34,LAMBDA(x,COUNTIFS(' + W + 'A2:A,">="&x,' + W + 'A2:A,"<"&(x+1),' + D + ',"Mac")+COUNTIFS(' + W + 'A2:A,">="&x,' + W + 'A2:A,"<"&(x+1),' + D + ',"Both")))');
  d.getRange('M5:M34').setNumberFormat('dd mmm');
  d.getRange('M3:Q34').setFontColor(GREY);

  // Charts
  d.getRange('B69').setValue('Trends').setFontWeight('bold').setFontSize(12);
  d.insertChart(d.newChart().asColumnChart()
    .addRange(d.getRange('M4:N34'))
    .setNumHeaders(1)
    .setOption('title', 'New sign-ups per day')
    .setOption('legend', { position: 'none' })
    .setOption('colors', [GREEN])
    .setOption('hAxis', { format: 'dd MMM', slantedText: true })
    .setOption('vAxis', { minValue: 0, format: '0' })
    .setOption('width', 600).setOption('height', 300)
    .setPosition(70, 2, 0, 0).build());
  d.insertChart(d.newChart().asPieChart()
    .addRange(d.getRange('B14:C17'))
    .setNumHeaders(1)
    .setOption('title', 'Windows vs Mac')
    .setOption('pieHole', 0.55)
    .setOption('colors', ['#3b7ddd', '#2b2b2b', GREEN])
    .setOption('width', 440).setOption('height', 300)
    .setPosition(70, 6, 40, 0).build());
  d.insertChart(d.newChart().asLineChart()
    .addRange(d.getRange('M4:M34')).addRange(d.getRange('P4:Q34'))
    .setNumHeaders(1)
    .setOption('title', 'Windows vs Mac demand per day')
    .setOption('colors', ['#3b7ddd', '#2b2b2b'])
    .setOption('hAxis', { format: 'dd MMM', slantedText: true })
    .setOption('vAxis', { minValue: 0, format: '0' })
    .setOption('width', 600).setOption('height', 300)
    .setPosition(86, 2, 0, 0).build());
  d.insertChart(d.newChart().asLineChart()
    .addRange(d.getRange('M4:M34')).addRange(d.getRange('O4:O34'))
    .setNumHeaders(1)
    .setOption('title', 'Waitlist size')
    .setOption('legend', { position: 'none' })
    .setOption('colors', [INK])
    .setOption('hAxis', { format: 'dd MMM', slantedText: true })
    .setOption('vAxis', { minValue: 0, format: '0' })
    .setOption('width', 440).setOption('height', 300)
    .setPosition(86, 6, 40, 0).build());
  d.insertChart(d.newChart().asBarChart()
    .addRange(d.getRange('E14:F24'))
    .setNumHeaders(1)
    .setOption('title', 'Top countries')
    .setOption('legend', { position: 'none' })
    .setOption('colors', [GREEN])
    .setOption('width', 600).setOption('height', 300)
    .setPosition(102, 2, 0, 0).build());
  d.insertChart(d.newChart().asPieChart()
    .addRange(d.getRange('H14:I24'))
    .setNumHeaders(1)
    .setOption('title', 'Where people came from')
    .setOption('pieHole', 0.55)
    .setOption('colors', [GREEN, '#1fe3a1', INK, '#7cffce', GREY, '#9ad9c2', '#2c6b57', '#c7efe1'])
    .setOption('width', 440).setOption('height', 300)
    .setPosition(102, 6, 40, 0).build());

  d.setFrozenRows(3);
  return d;
}
