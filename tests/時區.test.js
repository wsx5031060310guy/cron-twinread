'use strict';

const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const RUNNER_PATH = path.resolve(__dirname, '..', 'src', 'cron_twinread', 'js_runner.js');
const NODE_LIBRARIES = ['cron-parser', 'croner', 'cron'];
const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

function runSchedulers({ expressions, start, tz, count = 5, envTz }) {
  const startMs = typeof start === 'number' ? start : Date.parse(start);
  assert.ok(Number.isFinite(startMs), `invalid start timestamp: ${start}`);

  const env = { ...process.env };
  if (envTz !== undefined) {
    env.TZ = envTz;
  }

  const raw = execFileSync(process.execPath, [RUNNER_PATH], {
    input: JSON.stringify({
      expressions,
      start: startMs,
      tz,
      count,
      libraries: NODE_LIBRARIES,
      searchPaths: [__dirname],
    }),
    encoding: 'utf8',
    timeout: 15000,
    env,
  });

  const parsed = JSON.parse(raw);
  for (const lib of NODE_LIBRARIES) {
    assert.equal(
      parsed[lib]?.status,
      'ok',
      `${lib} should be ok, got: ${JSON.stringify(parsed[lib])}`,
    );
  }
  return parsed;
}

function isoRuns(output, lib, exprIndex = 0) {
  const entry = output[lib].results[exprIndex];
  assert.ok(Array.isArray(entry.runs), `${lib} returned error: ${entry.error}`);
  return entry.runs.map((ms) => new Date(ms).toISOString());
}

function msRuns(output, lib, exprIndex = 0) {
  const entry = output[lib].results[exprIndex];
  assert.ok(Array.isArray(entry.runs), `${lib} returned error: ${entry.error}`);
  return entry.runs;
}

function formatLocal(ms, timeZone) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(ms));
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${map.year}-${map.month}-${map.day} ${map.hour}:${map.minute}:${map.second}`;
}

function assertAllLibrariesMatch(output, expectedIsoList, exprIndex = 0) {
  for (const lib of NODE_LIBRARIES) {
    assert.deepEqual(
      isoRuns(output, lib, exprIndex),
      expectedIsoList,
      `unexpected runs for ${lib}`,
    );
  }
}

function assertFixedInterval(runsMs, expectedStepMs, label) {
  for (let i = 1; i < runsMs.length; i += 1) {
    assert.equal(
      runsMs[i] - runsMs[i - 1],
      expectedStepMs,
      `${label}: interval at index ${i} should be ${expectedStepMs}ms`,
    );
  }
}

describe('無現代 DST 時區（UTC、Asia/Taipei、Asia/Tokyo）在 DST 切換日的邊界行為', () => {
  const nonDstZones = [
    {
      tz: 'UTC',
      springStart: '2027-03-13T00:00:00Z',
      springDailyExpected: [
        '2027-03-13T02:30:00.000Z',
        '2027-03-14T02:30:00.000Z',
        '2027-03-15T02:30:00.000Z',
        '2027-03-16T02:30:00.000Z',
      ],
      springMidnightExpected: [
        '2027-03-14T00:00:00.000Z',
        '2027-03-15T00:00:00.000Z',
        '2027-03-16T00:00:00.000Z',
      ],
      fallStart: '2027-11-06T00:00:00Z',
      fallDailyExpected: [
        '2027-11-06T01:30:00.000Z',
        '2027-11-07T01:30:00.000Z',
        '2027-11-08T01:30:00.000Z',
        '2027-11-09T01:30:00.000Z',
      ],
      euSpringStart: '2027-03-27T00:00:00Z',
      euSpringExpected: [
        '2027-03-27T01:30:00.000Z',
        '2027-03-28T01:30:00.000Z',
        '2027-03-29T01:30:00.000Z',
      ],
      euFallStart: '2027-10-30T00:00:00Z',
      euFallExpected: [
        '2027-10-30T01:30:00.000Z',
        '2027-10-31T01:30:00.000Z',
        '2027-11-01T01:30:00.000Z',
      ],
    },
    {
      tz: 'Asia/Taipei',
      springStart: '2027-03-13T00:00:00+08:00',
      // 2027-03-14 02:30+08:00 對應 UTC 前一日 18:30Z
      springDailyExpected: [
        '2027-03-12T18:30:00.000Z',
        '2027-03-13T18:30:00.000Z',
        '2027-03-14T18:30:00.000Z',
        '2027-03-15T18:30:00.000Z',
      ],
      springMidnightExpected: [
        '2027-03-13T16:00:00.000Z',
        '2027-03-14T16:00:00.000Z',
        '2027-03-15T16:00:00.000Z',
      ],
      fallStart: '2027-11-06T00:00:00+08:00',
      fallDailyExpected: [
        '2027-11-05T17:30:00.000Z',
        '2027-11-06T17:30:00.000Z',
        '2027-11-07T17:30:00.000Z',
        '2027-11-08T17:30:00.000Z',
      ],
      euSpringStart: '2027-03-27T00:00:00+08:00',
      euSpringExpected: [
        '2027-03-26T17:30:00.000Z',
        '2027-03-27T17:30:00.000Z',
        '2027-03-28T17:30:00.000Z',
      ],
      euFallStart: '2027-10-30T00:00:00+08:00',
      euFallExpected: [
        '2027-10-29T17:30:00.000Z',
        '2027-10-30T17:30:00.000Z',
        '2027-10-31T17:30:00.000Z',
      ],
    },
    {
      tz: 'Asia/Tokyo',
      springStart: '2027-03-13T00:00:00+09:00',
      // 2027-03-14 02:30+09:00 對應 UTC 前一日 17:30Z
      springDailyExpected: [
        '2027-03-12T17:30:00.000Z',
        '2027-03-13T17:30:00.000Z',
        '2027-03-14T17:30:00.000Z',
        '2027-03-15T17:30:00.000Z',
      ],
      springMidnightExpected: [
        '2027-03-13T15:00:00.000Z',
        '2027-03-14T15:00:00.000Z',
        '2027-03-15T15:00:00.000Z',
      ],
      fallStart: '2027-11-06T00:00:00+09:00',
      fallDailyExpected: [
        '2027-11-05T16:30:00.000Z',
        '2027-11-06T16:30:00.000Z',
        '2027-11-07T16:30:00.000Z',
        '2027-11-08T16:30:00.000Z',
      ],
      euSpringStart: '2027-03-27T00:00:00+09:00',
      euSpringExpected: [
        '2027-03-26T16:30:00.000Z',
        '2027-03-27T16:30:00.000Z',
        '2027-03-28T16:30:00.000Z',
      ],
      euFallStart: '2027-10-30T00:00:00+09:00',
      euFallExpected: [
        '2027-10-29T16:30:00.000Z',
        '2027-10-30T16:30:00.000Z',
        '2027-10-31T16:30:00.000Z',
      ],
    },
  ];

  for (const zone of nonDstZones) {
    it(`${zone.tz} 在美國春季 DST 切換日（2027-03-14）不跳時且維持 24 小時間隔`, () => {
      // 刻意將執行環境 TZ 設為 America/New_York，確保排程不受主機時區污染
      const dailyOut = runSchedulers({
        expressions: ['30 2 * * *'],
        start: zone.springStart,
        tz: zone.tz,
        count: 4,
        envTz: 'America/New_York',
      });
      assertAllLibrariesMatch(dailyOut, zone.springDailyExpected);
      for (const lib of NODE_LIBRARIES) {
        const runs = msRuns(dailyOut, lib);
        assertFixedInterval(runs, DAY_MS, `${zone.tz} ${lib} spring daily`);
        assert.deepEqual(
          runs.map((ms) => formatLocal(ms, zone.tz)),
          [
            '2027-03-13 02:30:00',
            '2027-03-14 02:30:00',
            '2027-03-15 02:30:00',
            '2027-03-16 02:30:00',
          ],
        );
      }

      const midnightOut = runSchedulers({
        expressions: ['0 0 * * *'],
        start: zone.springStart,
        tz: zone.tz,
        count: 3,
        envTz: 'America/New_York',
      });
      assertAllLibrariesMatch(midnightOut, zone.springMidnightExpected);
      for (const lib of NODE_LIBRARIES) {
        assertFixedInterval(msRuns(midnightOut, lib), DAY_MS, `${zone.tz} ${lib} spring midnight`);
      }
    });

    it(`${zone.tz} 在美國秋季 DST 切換日（2027-11-07）不重複觸發且維持 24 小時間隔`, () => {
      const out = runSchedulers({
        expressions: ['30 1 * * *'],
        start: zone.fallStart,
        tz: zone.tz,
        count: 4,
        envTz: 'America/New_York',
      });
      assertAllLibrariesMatch(out, zone.fallDailyExpected);
      for (const lib of NODE_LIBRARIES) {
        const runs = msRuns(out, lib);
        assertFixedInterval(runs, DAY_MS, `${zone.tz} ${lib} fall daily`);
        assert.deepEqual(
          runs.map((ms) => formatLocal(ms, zone.tz)),
          [
            '2027-11-06 01:30:00',
            '2027-11-07 01:30:00',
            '2027-11-08 01:30:00',
            '2027-11-09 01:30:00',
          ],
        );
      }
    });

    it(`${zone.tz} 在歐洲春秋 DST 切換日（2027-03-28、2027-10-31）維持穩定排程`, () => {
      const springOut = runSchedulers({
        expressions: ['30 1 * * *'],
        start: zone.euSpringStart,
        tz: zone.tz,
        count: 3,
        envTz: 'Europe/London',
      });
      assertAllLibrariesMatch(springOut, zone.euSpringExpected);

      const fallOut = runSchedulers({
        expressions: ['30 1 * * *'],
        start: zone.euFallStart,
        tz: zone.tz,
        count: 3,
        envTz: 'Europe/London',
      });
      assertAllLibrariesMatch(fallOut, zone.euFallExpected);
    });

    it(`${zone.tz} 在 2027-03-14 與 2027-11-07 整點排程皆為嚴格 24 次且逐小時遞增`, () => {
      const offset = zone.tz === 'UTC' ? 'Z' : zone.tz === 'Asia/Taipei' ? '+08:00' : '+09:00';
      for (const day of ['2027-03-14', '2027-11-07']) {
        const startIso = `${day}T00:00:00${offset}`;
        // 從 23:59:59 前一秒開始，應覆蓋該日 00:00..23:00 共 24 個整點
        const beforeMidnight = Date.parse(startIso) - 1000;
        const out = runSchedulers({
          expressions: ['0 * * * *'],
          start: beforeMidnight,
          tz: zone.tz,
          count: 24,
          envTz: 'America/New_York',
        });
        const expectedLocalHours = Array.from({ length: 24 }, (_, h) =>
          `${day} ${String(h).padStart(2, '0')}:00:00`,
        );
        for (const lib of NODE_LIBRARIES) {
          const runs = msRuns(out, lib);
          assert.equal(runs.length, 24);
          assertFixedInterval(runs, HOUR_MS, `${zone.tz} ${lib} ${day} hourly`);
          assert.deepEqual(
            runs.map((ms) => formatLocal(ms, zone.tz)),
            expectedLocalHours,
          );
        }
      }
    });
  }
});

describe('歷史 DST 切換日（Asia/Taipei 1979 與 Asia/Tokyo 1951）邊界行為', () => {
  it('Asia/Taipei 1979-07-01 春季夏令時間開始（00:00+08 -> 01:00+09）缺口處理一致反映各排程器差異', () => {
    const out = runSchedulers({
      expressions: ['30 0 * * *'],
      start: '1979-06-30T00:00:00+08:00',
      tz: 'Asia/Taipei',
      count: 4,
    });
    assert.deepEqual(isoRuns(out, 'cron-parser'), [
      '1979-06-29T16:30:00.000Z', // 1979-06-30 00:30+08:00
      '1979-06-30T16:30:00.000Z', // 1979-07-01 01:30+09:00（向後推移 1 小時）
      '1979-07-01T15:30:00.000Z', // 1979-07-02 00:30+09:00
      '1979-07-02T15:30:00.000Z',
    ]);
    for (const lib of ['croner', 'cron']) {
      assert.deepEqual(isoRuns(out, lib), [
        '1979-06-29T16:30:00.000Z',
        '1979-06-30T16:00:00.000Z', // 1979-07-01 01:00+09:00（貼齊跳時後首個合法時刻）
        '1979-07-01T15:30:00.000Z',
        '1979-07-02T15:30:00.000Z',
      ]);
    }
  });

  it('Asia/Taipei 1979-09-30 秋季夏令時間結束（24:00+09 -> 23:00+08）重疊時段僅觸發一次並間隔 25 小時', () => {
    const out = runSchedulers({
      expressions: ['30 23 * * *'],
      start: '1979-09-29T00:00:00+09:00',
      tz: 'Asia/Taipei',
      count: 4,
    });
    assertAllLibrariesMatch(out, [
      '1979-09-29T14:30:00.000Z', // 1979-09-29 23:30+09:00
      '1979-09-30T14:30:00.000Z', // 1979-09-30 23:30+09:00（首次出現）
      '1979-10-01T15:30:00.000Z', // 1979-10-01 23:30+08:00（與前次相隔 25 小時）
      '1979-10-02T15:30:00.000Z',
    ]);
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib);
      assert.equal(runs[2] - runs[1], 25 * HOUR_MS);
    }
  });

  it('Asia/Tokyo 1951-05-06 春季夏令時間開始（00:00+09 -> 01:00+10）缺口處理', () => {
    const out = runSchedulers({
      expressions: ['30 0 * * *'],
      start: '1951-05-05T00:00:00+09:00',
      tz: 'Asia/Tokyo',
      count: 4,
    });
    assert.deepEqual(isoRuns(out, 'cron-parser'), [
      '1951-05-04T15:30:00.000Z',
      '1951-05-05T15:30:00.000Z', // 1951-05-06 01:30+10:00
      '1951-05-06T14:30:00.000Z',
      '1951-05-07T14:30:00.000Z',
    ]);
    for (const lib of ['croner', 'cron']) {
      assert.deepEqual(isoRuns(out, lib), [
        '1951-05-04T15:30:00.000Z',
        '1951-05-05T15:00:00.000Z', // 1951-05-06 01:00+10:00
        '1951-05-06T14:30:00.000Z',
        '1951-05-07T14:30:00.000Z',
      ]);
    }
  });

  it('Asia/Tokyo 1951-09-08 秋季夏令時間結束（24:00+10 -> 23:00+09）重疊時段僅觸發一次並間隔 25 小時', () => {
    const out = runSchedulers({
      expressions: ['30 23 * * *'],
      start: '1951-09-07T00:00:00+10:00',
      tz: 'Asia/Tokyo',
      count: 4,
    });
    assertAllLibrariesMatch(out, [
      '1951-09-07T13:30:00.000Z',
      '1951-09-08T13:30:00.000Z',
      '1951-09-09T14:30:00.000Z',
      '1951-09-10T14:30:00.000Z',
    ]);
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib);
      assert.equal(runs[2] - runs[1], 25 * HOUR_MS);
    }
  });
});

describe('現行 DST 地區（America/New_York、Europe/London、Australia/Sydney）切換日邊界行為', () => {
  it('America/New_York 春季跳時日（2027-03-14）：缺口時刻、午夜 23 小時日與整點跳時', () => {
    const out = runSchedulers({
      expressions: ['30 2 * * *', '0 0 * * *', '0 * * * *'],
      start: '2027-03-14T00:00:00-05:00',
      tz: 'America/New_York',
      count: 4,
    });

    // 1. 缺口時刻 02:30：cron-parser 推至 03:30 EDT，croner/cron 貼齊 03:00 EDT
    assert.deepEqual(isoRuns(out, 'cron-parser', 0), [
      '2027-03-14T07:30:00.000Z',
      '2027-03-15T06:30:00.000Z',
      '2027-03-16T06:30:00.000Z',
      '2027-03-17T06:30:00.000Z',
    ]);
    for (const lib of ['croner', 'cron']) {
      assert.deepEqual(isoRuns(out, lib, 0), [
        '2027-03-14T07:00:00.000Z',
        '2027-03-15T06:30:00.000Z',
        '2027-03-16T06:30:00.000Z',
        '2027-03-17T06:30:00.000Z',
      ]);
    }

    // 2. 午夜排程：2027-03-14 00:00-05:00（05:00Z）到 2027-03-15 00:00-04:00（04:00Z）僅 23 小時
    const startMs = Date.parse('2027-03-14T00:00:00-05:00');
    assertAllLibrariesMatch(
      out,
      [
        '2027-03-15T04:00:00.000Z',
        '2027-03-16T04:00:00.000Z',
        '2027-03-17T04:00:00.000Z',
        '2027-03-18T04:00:00.000Z',
      ],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib, 1);
      assert.equal(runs[0] - startMs, 23 * HOUR_MS);
      assert.equal(runs[1] - runs[0], DAY_MS);
    }

    // 3. 整點排程：本地時間從 01:00 直接跳至 03:00，UTC 間隔仍為 1 小時
    assertAllLibrariesMatch(
      out,
      [
        '2027-03-14T06:00:00.000Z',
        '2027-03-14T07:00:00.000Z',
        '2027-03-14T08:00:00.000Z',
        '2027-03-14T09:00:00.000Z',
      ],
      2,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib, 2);
      assertFixedInterval(runs, HOUR_MS, `NY spring hourly ${lib}`);
      assert.deepEqual(
        runs.map((ms) => formatLocal(ms, 'America/New_York')),
        [
          '2027-03-14 01:00:00',
          '2027-03-14 03:00:00',
          '2027-03-14 04:00:00',
          '2027-03-14 05:00:00',
        ],
      );
    }
  });

  it('America/New_York 秋季回撥日（2027-11-07）：重疊時刻、午夜 25 小時日與整點雙次 01:00', () => {
    const out = runSchedulers({
      expressions: ['30 1 * * *', '0 0 * * *', '0 * * * *'],
      start: '2027-11-07T00:00:00-04:00',
      tz: 'America/New_York',
      count: 4,
    });

    // 1. 重疊時刻 01:30：三個 Node 排程器皆於首次 01:30 EDT 觸發一次，下次為 25 小時後
    assertAllLibrariesMatch(
      out,
      [
        '2027-11-07T05:30:00.000Z',
        '2027-11-08T06:30:00.000Z',
        '2027-11-09T06:30:00.000Z',
        '2027-11-10T06:30:00.000Z',
      ],
      0,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib, 0);
      assert.equal(runs[1] - runs[0], 25 * HOUR_MS);
    }

    // 2. 午夜排程：2027-11-07 00:00-04:00（04:00Z）到 2027-11-08 00:00-05:00（05:00Z）共 25 小時
    const startMs = Date.parse('2027-11-07T00:00:00-04:00');
    assertAllLibrariesMatch(
      out,
      [
        '2027-11-08T05:00:00.000Z',
        '2027-11-09T05:00:00.000Z',
        '2027-11-10T05:00:00.000Z',
        '2027-11-11T05:00:00.000Z',
      ],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib, 1);
      assert.equal(runs[0] - startMs, 25 * HOUR_MS);
      assert.equal(runs[1] - runs[0], DAY_MS);
    }

    // 3. 整點排程：01:00 EDT（05:00Z）與 01:00 EST（06:00Z）各觸發一次
    assertAllLibrariesMatch(
      out,
      [
        '2027-11-07T05:00:00.000Z',
        '2027-11-07T06:00:00.000Z',
        '2027-11-07T07:00:00.000Z',
        '2027-11-07T08:00:00.000Z',
      ],
      2,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(out, lib, 2);
      assertFixedInterval(runs, HOUR_MS, `NY fall hourly ${lib}`);
      assert.deepEqual(
        runs.map((ms) => formatLocal(ms, 'America/New_York')),
        [
          '2027-11-07 01:00:00',
          '2027-11-07 01:00:00',
          '2027-11-07 02:00:00',
          '2027-11-07 03:00:00',
        ],
      );
    }
  });

  it('Europe/London 春季（2027-03-28）與秋季（2027-10-31）DST 切換邊界', () => {
    const springOut = runSchedulers({
      expressions: ['30 1 * * *', '0 0 * * *'],
      start: '2027-03-27T00:00:00Z',
      tz: 'Europe/London',
      count: 3,
    });
    assert.deepEqual(isoRuns(springOut, 'cron-parser', 0), [
      '2027-03-27T01:30:00.000Z',
      '2027-03-28T01:30:00.000Z', // 02:30 BST
      '2027-03-29T00:30:00.000Z',
    ]);
    for (const lib of ['croner', 'cron']) {
      assert.deepEqual(isoRuns(springOut, lib, 0), [
        '2027-03-27T01:30:00.000Z',
        '2027-03-28T01:00:00.000Z', // 02:00 BST
        '2027-03-29T00:30:00.000Z',
      ]);
    }
    assertAllLibrariesMatch(
      springOut,
      ['2027-03-28T00:00:00.000Z', '2027-03-28T23:00:00.000Z', '2027-03-29T23:00:00.000Z'],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(springOut, lib, 1);
      assert.equal(runs[1] - runs[0], 23 * HOUR_MS);
    }

    const fallOut = runSchedulers({
      expressions: ['30 1 * * *', '0 0 * * *'],
      start: '2027-10-30T00:00:00+01:00',
      tz: 'Europe/London',
      count: 3,
    });
    assertAllLibrariesMatch(
      fallOut,
      ['2027-10-30T00:30:00.000Z', '2027-10-31T00:30:00.000Z', '2027-11-01T01:30:00.000Z'],
      0,
    );
    assertAllLibrariesMatch(
      fallOut,
      ['2027-10-30T23:00:00.000Z', '2027-11-01T00:00:00.000Z', '2027-11-02T00:00:00.000Z'],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(fallOut, lib, 1);
      assert.equal(runs[1] - runs[0], 25 * HOUR_MS);
    }
  });

  it('Australia/Sydney（南半球）秋季回撥（2027-04-04）與春季跳時（2027-10-03）邊界', () => {
    const fallOut = runSchedulers({
      expressions: ['30 2 * * *', '0 0 * * *'],
      start: '2027-04-03T00:00:00+11:00',
      tz: 'Australia/Sydney',
      count: 3,
    });
    assertAllLibrariesMatch(
      fallOut,
      ['2027-04-02T15:30:00.000Z', '2027-04-03T15:30:00.000Z', '2027-04-04T16:30:00.000Z'],
      0,
    );
    assertAllLibrariesMatch(
      fallOut,
      ['2027-04-03T13:00:00.000Z', '2027-04-04T14:00:00.000Z', '2027-04-05T14:00:00.000Z'],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(fallOut, lib, 1);
      assert.equal(runs[1] - runs[0], 25 * HOUR_MS);
    }

    const springOut = runSchedulers({
      expressions: ['30 2 * * *', '0 0 * * *'],
      start: '2027-10-02T00:00:00+10:00',
      tz: 'Australia/Sydney',
      count: 3,
    });
    assert.deepEqual(isoRuns(springOut, 'cron-parser', 0), [
      '2027-10-01T16:30:00.000Z',
      '2027-10-02T16:30:00.000Z', // 2027-10-03 03:30+11:00
      '2027-10-03T15:30:00.000Z',
    ]);
    for (const lib of ['croner', 'cron']) {
      assert.deepEqual(isoRuns(springOut, lib, 0), [
        '2027-10-01T16:30:00.000Z',
        '2027-10-02T16:00:00.000Z', // 2027-10-03 03:00+11:00
        '2027-10-03T15:30:00.000Z',
      ]);
    }
    assertAllLibrariesMatch(
      springOut,
      ['2027-10-02T14:00:00.000Z', '2027-10-03T13:00:00.000Z', '2027-10-04T13:00:00.000Z'],
      1,
    );
    for (const lib of NODE_LIBRARIES) {
      const runs = msRuns(springOut, lib, 1);
      assert.equal(runs[1] - runs[0], 23 * HOUR_MS);
    }
  });
});

describe('起始時間邊界（剛好命中排程時刻與 DST 切換前後 1 秒）', () => {
  it('UTC、Asia/Taipei、Asia/Tokyo 起始時刻剛好命中 02:30 時嚴格回傳隔日排程', () => {
    const cases = [
      {
        tz: 'UTC',
        start: '2027-03-14T02:30:00Z',
        expected: ['2027-03-15T02:30:00.000Z', '2027-03-16T02:30:00.000Z'],
      },
      {
        tz: 'Asia/Taipei',
        start: '2027-03-14T02:30:00+08:00',
        expected: ['2027-03-14T18:30:00.000Z', '2027-03-15T18:30:00.000Z'],
      },
      {
        tz: 'Asia/Tokyo',
        start: '2027-03-14T02:30:00+09:00',
        expected: ['2027-03-14T17:30:00.000Z', '2027-03-15T17:30:00.000Z'],
      },
    ];
    for (const c of cases) {
      const startMs = Date.parse(c.start);
      const out = runSchedulers({
        expressions: ['30 2 * * *'],
        start: startMs,
        tz: c.tz,
        count: 2,
      });
      assertAllLibrariesMatch(out, c.expected);
      for (const lib of NODE_LIBRARIES) {
        assert.ok(msRuns(out, lib)[0] > startMs, `${c.tz} ${lib} first run must be strictly > start`);
      }
    }
  });

  it('America/New_York 春季跳時 03:00 EDT 前後 1 秒的邊界判定', () => {
    const before = runSchedulers({
      expressions: ['0 3 * * *'],
      start: '2027-03-14T06:59:59Z',
      tz: 'America/New_York',
      count: 2,
    });
    assertAllLibrariesMatch(before, ['2027-03-14T07:00:00.000Z', '2027-03-15T07:00:00.000Z']);

    const after = runSchedulers({
      expressions: ['0 3 * * *'],
      start: '2027-03-14T07:00:01Z',
      tz: 'America/New_York',
      count: 2,
    });
    assertAllLibrariesMatch(after, ['2027-03-15T07:00:00.000Z', '2027-03-16T07:00:00.000Z']);
  });

  it('America/New_York 秋季回撥首次 01:30 EDT 前後 1 秒：越過首次後不再觸發第二次 01:30 EST', () => {
    const before = runSchedulers({
      expressions: ['30 1 * * *'],
      start: '2027-11-07T05:29:59Z',
      tz: 'America/New_York',
      count: 2,
    });
    assertAllLibrariesMatch(before, ['2027-11-07T05:30:00.000Z', '2027-11-08T06:30:00.000Z']);

    const afterFirst = runSchedulers({
      expressions: ['30 1 * * *'],
      start: '2027-11-07T05:30:01Z',
      tz: 'America/New_York',
      count: 2,
    });
    assertAllLibrariesMatch(afterFirst, ['2027-11-08T06:30:00.000Z', '2027-11-09T06:30:00.000Z']);
  });
});
