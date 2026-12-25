'use strict';
const fs = require('fs');
const path = require('path');
const {createRequire} = require('module');
const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const output = {};
const limitDate = new Date(request.start);
if (limitDate.getUTCMonth() === 1 && limitDate.getUTCDate() === 29) limitDate.setUTCDate(28);
limitDate.setUTCFullYear(limitDate.getUTCFullYear() + 5);
const limit = limitDate.getTime();

// cron gives up 8 years after today, wherever the search starts, so a later start looks like a rejection.
// Move the clock of the luxon it uses up to the search start (plus a day, as it compares local time as UTC).
function cronNextDate(cronTime, current, resolved) {
  let settings;
  try {
    settings = createRequire(resolved)('luxon').Settings;
  } catch (_) {
    return cronTime.getNextDateFrom(current, request.tz).toJSDate();
  }
  const now = settings.now;
  const searchFrom = Math.max(Date.now(), current.getTime() + 24 * 60 * 60 * 1000);
  settings.now = () => searchFrom;
  try {
    return cronTime.getNextDateFrom(current, request.tz).toJSDate();
  } finally {
    settings.now = now;
  }
}

// A function that takes an instant and returns the library's next run after it, or null if there is none.
function createSearch(name, module, expr, resolved) {
  if (name === 'croner') {
    const job = new module.Cron(expr, {timezone: request.tz, paused: true});
    return after => {
      const [next] = job.nextRuns(1, new Date(after));
      // croner has no runs after the year 2999. A schedule that has run always runs again, so it stopped early.
      if (!next) throw new Error('no more runs');
      return next.getTime();
    };
  }
  if (name === 'cron') {
    const cronTime = new module.CronTime(expr, request.tz);
    return after => {
      try {
        return cronNextDate(cronTime, new Date(after), resolved).getTime();
      } catch (error) {
        if (String(error.message || error).includes('No execution date was found in the next 8 years.')) return null;
        throw error;
      }
    };
  }
  let parser;
  let position;
  return after => {
    if (after !== position) parser = module.CronExpressionParser.parse(expr, {currentDate: new Date(after), tz: request.tz});
    position = parser.next().toDate().getTime();
    return position;
  };
}

// The first run on each local date, like _first_run_of_each_day in libs.py.
function firstRunOfEachDay(search, deadline) {
  const starts = request.dayStarts;
  const runs = [];
  let value = search(request.start);
  while (value !== null && value < starts[starts.length - 1]) {
    if (Date.now() > deadline) throw new Error('timed out');
    runs.push(value);
    const tomorrow = starts.find(start => start > value);
    value = search(value);
    if (value !== null && value < tomorrow) {
      value = search(tomorrow - 1000);
      if (value !== null && value < tomorrow) throw new Error('the search does not move forward');
    }
  }
  return runs;
}

for (const name of request.libraries) {
  let resolved;
  try {
    resolved = require.resolve(name, {paths: request.searchPaths});
  } catch (_) {
    output[name] = {status: 'skipped', reason: 'not installed (run cron-twinread --install-js, or run from a project that has it)'};
    continue;
  }
  let directory = path.dirname(resolved);
  let pkg;
  while (true) {
    const filename = path.join(directory, 'package.json');
    if (fs.existsSync(filename)) {
      const candidate = JSON.parse(fs.readFileSync(filename, 'utf8'));
      if (candidate.name === name) { pkg = candidate; break; }
    }
    const parent = path.dirname(directory);
    if (parent === directory) throw new Error(`package metadata missing: ${name}`);
    directory = parent;
  }
  if (name === 'cron-parser' && !/^5\./.test(pkg.version || '')) {
    output[name] = {status: 'skipped', reason: `unsupported cron-parser ${pkg.version || 'unknown'} (requires 5.x)`};
    continue;
  }
  const module = require(resolved);
  const results = [];
  // One slow library must not use up the 30 seconds that all three share.
  const deadline = Date.now() + 9000;
  for (const expr of request.expressions) {
    try {
      if (request.dayStarts) {
        if (Date.now() > deadline) throw new Error('timed out');
        results.push({runs: firstRunOfEachDay(createSearch(name, module, expr, resolved), deadline)});
        continue;
      }
      let dates;
      if (name === 'cron-parser') {
        const parser = module.CronExpressionParser.parse(expr, {currentDate: new Date(request.start), tz: request.tz});
        dates = [];
        for (let i = 0; i < request.count; i++) {
          let next;
          try {
            next = parser.next().toDate().getTime();
          } catch (error) {
            // It accepted the expression and ran, then got stuck (Lord Howe's 30-minute DST change does this).
            if (dates.length && String(error.message || error).includes('loop limit exceeded')) break;
            throw error;
          }
          if (next > limit) break;
          dates.push(next);
        }
      } else if (name === 'croner') {
        dates = new module.Cron(expr, {timezone: request.tz, paused: true}).nextRuns(request.count, new Date(request.start)).map(d => d.getTime());
      } else {
        const cronTime = new module.CronTime(expr, request.tz);
        let current = new Date(request.start);
        dates = [];
        for (let i = 0; i < request.count; i++) {
          try {
            current = cronNextDate(cronTime, current, resolved);
          } catch (error) {
            if (dates.length && String(error.message || error).includes('No execution date was found in the next 8 years.')) break;
            throw error;
          }
          if (current.getTime() > limit) break;
          dates.push(current.getTime());
        }
      }
      results.push({runs: dates.filter(ms => ms <= limit)});
    } catch (error) {
      results.push({error: String(error.message || error).split('\n')[0].slice(0, 200)});
    }
  }
  output[name] = {status: 'ok', version: pkg.version, path: resolved, results};
}
process.stdout.write(JSON.stringify(output));
