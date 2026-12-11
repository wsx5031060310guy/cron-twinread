# cron-twinread 第一版規格（2026-12-10）

## 一句話

把同一個 cron 運算式交給 Python 和 Node 實際在用的排程函式庫，從同一個起點各算下 N 次執行時間，分組列出哪些函式庫讀法不同、哪些直接拒絕，並說明差在哪（例如「少了 A 有的執行」「在夏令時間切換附近不同」）。

使用者：排程寫在一個函式庫、實際跑在另一個函式庫的團隊（Airflow 用 croniter、BullMQ 用 cron-parser、Celery beat、APScheduler），以及替他們寫排程的 coding agent。

## 範圍

**做：**
- 指令 `cron-twinread EXPR [EXPR ...]`，選項：
  - `--from ISO8601`：起點。沒寫時區就當成 `--tz` 的當地時間。預設是現在時間（UTC，秒數捨去）。
  - `--tz NAME`：IANA 時區名稱，預設 `UTC`。
  - `--count N`：每個函式庫算幾次，1～20，預設 5。
  - `--libs LIST`：逗號分隔，只跑指定的函式庫。
  - `--json`
  - `--install-js`：把 Node 函式庫裝到快取資料夾（見下文）。
- 六個函式庫，名稱和順序固定（下文稱「標準順序」）：`croniter`、`apscheduler`、`celery`、`cron-parser`、`croner`、`cron`。
- 輸出要寫上當次各函式庫的版本，因為改版就可能改變讀法。

**不做（第一版）：**
- Kubernetes CronJob、GitHub Actions、systemd timer、Vixie cron 本體：本機沒辦法直接問它們下一次是什麼時候。README 要寫明。
- node-schedule（內部用 cron-parser 4.x）、node-cron。
- 讀 crontab 檔、MCP server、自動修正運算式。

## 套件

- PyPI 名稱 `cron-twinread`；匯入名稱 `cron_twinread`；指令 `cron-twinread`（`pyproject.toml` 已寫好，不要改相依套件和版本）。
- `src/` 版面，Python `>=3.11`。執行期相依只有 `croniter`、`APScheduler<4`、`celery`，其餘只用標準函式庫（時區用 `zoneinfo`）。
- 用 uv 管理：`uv run pytest` 要能直接跑。`uv.lock` 要 commit。驗收值是用 `[tool.uv] constraint-dependencies` 釘住的版本實測的。
- 版本號只寫在 `pyproject.toml`（`0.1.0`）。`__version__` 用 `importlib.metadata.version("cron-twinread")` 讀。
- 檔案：
  - `src/cron_twinread/libs.py`：六個函式庫的轉接、可用性和版本偵測、`--install-js`。
  - `src/cron_twinread/js_runner.js`：Node 端腳本（以 package data 發布，`pyproject.toml` 已設定）。
  - `src/cron_twinread/compare.py`：分組、差異類型、提示、報告資料結構。
  - `src/cron_twinread/cli.py`：argparse、文字與 JSON 輸出、結束碼。
  - `src/cron_twinread/__init__.py`
- 已備好的檔案（不要改）：
  - `tests/expected.json`：2026-12-10 實測的 22 個運算式、六個函式庫的結果（UTC 時間）。
  - `tests/package.json`、`tests/package-lock.json`：把測試用的 Node 函式庫固定在 cron-parser 5.10.7、croner 11.1.0、cron 4.4.2。用 `npm ci --prefix tests --ignore-scripts` 安裝。

## 時間規則

- 所有函式庫拿到同一個起點，各自回傳**嚴格晚於起點**的前 `count` 次執行時間。
- 比對一律用 UTC 時間點，精確到秒。
- 顯示時一律從 UTC 時間點換成 `--tz`（`astimezone(ZoneInfo(tz))`），**不要沿用函式庫自己附的時差**。實測 APScheduler 會把不存在的當地時間 02:30 標成 `-05:00`。
- 搜尋上限是起點後 5 年。超過還找不到就停止，回傳已找到的部分（可能是空的）。

## 函式庫

每個函式庫先判斷可不可用：
- 可用：附 `version`。
- `skipped`：附 `reason`。Python 三個是必要相依，只有在 import 失敗時才 skipped。

可用的函式庫對每個運算式回傳一個結果：
- `ok`：`runs` 是 UTC 時間點清單，可能是空的（函式庫接受了運算式，但不會執行）。
- `rejects`：函式庫丟出任何例外。附 `error`：例外訊息的第一行，最多 200 字。cron 運算式不是秘密，訊息可以照印。

| 名稱 | 怎麼算 | 版本 |
|---|---|---|
| `croniter` | `croniter(expr, start)`，`start` 是起點換成 `--tz` 的時間；呼叫 `get_next(datetime)` `count` 次。全部用預設參數（`day_or=True`；6 個欄位時，秒數是最後一欄）。 | `importlib.metadata.version("croniter")` |
| `apscheduler` | `CronTrigger.from_crontab(expr, timezone=ZoneInfo(tz))`。重複呼叫 `get_next_fire_time(None, now)`，第一次的 `now` 是起點加 1 微秒，之後是上一次結果加 1 微秒，遇到 `None` 就停。**加 1 微秒要先換成 UTC 再加、再換回 `--tz`**：直接在有時區的 datetime 上加，是用當地時鐘算，碰到夏令時間結束那一小時會一直回到同一個時間點（實測）。 | `importlib.metadata.version("APScheduler")` |
| `celery` | 只接受 5 個欄位，否則 rejects，訊息 `celery crontab takes exactly 5 fields`（`@daily` 這類別名也是）。建一個 `Celery(set_as_current=False)` app，`conf.timezone = tz`、`conf.enable_utc = True`，再建 `crontab(minute=, hour=, day_of_month=, month_of_year=, day_of_week=, app=app, nowfun=...)`，建構時的例外算 rejects。**下一次執行的定義照 beat 的行為**：從上一次執行時間 `last`（一開始是起點）往後，找第一個整分鐘 `t > last`，使得 `nowfun` 回傳 `t`（換成 `--tz`）時 `is_due(last_run_at=last)` 的第一個值是 `True`；找到就把 `last` 設成 `t`。測試裡有逐分鐘的參考做法；實作可以先用 `remaining_estimate` 跳到附近再逐分鐘找，但結果必須和參考做法一致，而且整套測試要在 60 秒內跑完。 | `importlib.metadata.version("celery")` |
| `cron-parser` | Node：`CronExpressionParser.parse(expr, {currentDate: new Date(起點毫秒), tz})`，呼叫 `next()` `count` 次。 | 函式庫的 `package.json` |
| `croner` | Node：`new Cron(expr, {timezone: tz, paused: true}).nextRuns(count, new Date(起點毫秒))`。 | 同上 |
| `cron` | Node（npm 上的 `cron`，kelektiv/node-cron）：`new CronTime(expr, tz)`，重複呼叫 `getNextDateFrom(上一次, tz)`，第一次從起點開始。 | 同上 |

### Node 端

- 一次執行只開一個 `node js_runner.js` 子行程（不要用 shell），從 stdin 傳 JSON：起點毫秒、時區、次數、運算式清單、要跑的函式庫、搜尋路徑。從 stdout 讀 JSON：每個函式庫的版本與路徑（或找不到的原因），以及每個運算式的 `runs`（毫秒）或 `error`。
- 找函式庫：`require.resolve(name, {paths: [process.cwd(), 快取資料夾]})`。**目前資料夾優先**，因為使用者專案裡裝的版本才是他們實際在跑的。版本從解析到的檔案往上找，第一個 `name` 等於函式庫名稱的 `package.json`。測試要能把搜尋路徑指到 `tests/`。
- 找不到 `node`：三個 Node 函式庫都 skipped，reason `node not found`。找不到某個函式庫：reason `not installed (run cron-twinread --install-js, or run from a project that has it)`。
- 子行程逾時 30 秒，逾時就三個都 skipped，reason `node timed out`。

### `--install-js`

- 快取資料夾：`$XDG_CACHE_HOME/cron-twinread/node`，沒設就 `~/.cache/cron-twinread/node`。
- 先印出要執行的指令，再執行（不用 shell）：`npm install --prefix <快取資料夾> --ignore-scripts --no-audit --no-fund cron-parser@5.10.7 croner@11.1.0 cron@4.4.2`。
- 成功時，沒有給運算式就結束碼 0；有給就接著比對。找不到 `npm` 或安裝失敗就結束碼 3。

## 比對

每個運算式分開比，只看可用的函式庫（skipped 的不算）。

1. **讀法**：`ok` 的函式庫，讀法是它的 UTC 時間點序列；`rejects` 的函式庫，讀法一律是「拒絕」，不管訊息內容。
2. **分組**：讀法相同的函式庫分成一組。只有一組就是 `same`，否則是 `differ`。
3. **組的順序**：成員多的在前；一樣多時，比較各組在標準順序裡最前面的成員，較前的排前面。第一組叫 `A`，之後依序是 `B`、`C`……
4. **差異類型**：A 組沒有類型（`null`）。其他組各自跟 A 組比，**依序**檢查以下規則，第一條成立就停。`a` 是 A 組的讀法，`x` 是這組的讀法：

| 類型 | 條件 | 說明文字（文字輸出用） |
|---|---|---|
| `rejects` | x 是拒絕 | rejects the expression |
| `accepts` | a 是拒絕，x 至少有一次執行 | accepts it where A rejects |
| `never_runs` | x 是空清單 | accepted, but never runs |
| `runs_anyway` | a 是空清單，x 至少有一次執行 | runs where A never runs |
| `dst` | 兩邊第一個不同的時間點中，有一個在 `--tz` 的時差改變前後 26 小時內（`t-26h` 和 `t+26h` 的 UTC 時差不同） | differs around a DST change |
| `fewer_runs` | 視窗是「起點之後到 `min(a 最後一次, x 最後一次)`（含）」。視窗內 x 的時間點是 a 的真子集 | skips runs A has |
| `more_runs` | 視窗內 a 的時間點是 x 的真子集 | runs at times A does not |
| `different_times` | 以上都不成立 | runs at different times |

「第一個不同的時間點」：兩邊都有執行時，第一個 `a[i] != x[i]` 的索引 `i`；如果其中一邊先用完，那個位置記成 `null`。報告裡每個非 A、兩邊都有執行的組都要附 `first_diff: {index, a, x}`。

5. **提示**：只在 `differ` 時附上，只看運算式字面、5 個欄位時才檢查（`@` 別名例外），依下表順序：

| 代碼 | 條件 | 說明文字 |
|---|---|---|
| `day_fields_both_set` | 5 個欄位，第 3 欄和第 5 欄都不是 `*` 或 `?` | day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both |
| `numeric_weekday` | 5 個欄位，第 5 欄含數字 | day-of-week uses numbers: classic cron reads 0 and 7 as Sunday, some libraries count from Monday or reject 7 |
| `six_fields` | 6 個欄位 | six fields: libraries disagree on whether the extra field is seconds first, seconds last, or an error |
| `alias` | 以 `@` 開頭 | @ aliases are not supported everywhere |
| `extended_syntax` | 5 個欄位，第 3 欄含 `L`、`W` 或 `?`，或第 5 欄含 `L`、`#` 或 `?`（不分大小寫） | L, W, # and ? are extensions; not every library accepts them |

## 結束碼

| 碼 | 意思 |
|---|---|
| 0 | 至少 2 個函式庫可用，每個運算式都是 `same`（全部拒絕也算一致） |
| 1 | 至少 2 個函式庫可用，有運算式是 `differ` |
| 2 | 可用的函式庫少於 2 個，無法比對 |
| 3 | 參數錯誤：沒有運算式（而且沒有 `--install-js`）、`--from` 格式錯、時區不存在、`--libs` 有不認得的名稱、`--count` 超出範圍、`--install-js` 失敗。argparse 的錯誤也要回 3，不是 2 |

## 輸出

### 文字（預設）

```
cron-twinread 0.1.0  from Tue 2026-12-01 00:00 UTC  5 runs each
read by: croniter 7.0.0, apscheduler 3.11.3, celery 5.7.0, cron-parser 5.10.7, croner 11.1.0, cron 4.4.2
skipped: none

DIFF  0 0 1 * MON  2 different readings
  A  croniter, cron-parser, croner, cron
     Mon 2026-12-07 00:00, Mon 2026-12-14 00:00, Mon 2026-12-21 00:00, ...
  B  apscheduler, celery  -- skips runs A has
     Mon 2027-02-01 00:00, Mon 2027-03-01 00:00, Mon 2027-11-01 00:00, ...
     first differs at run 1: A has Mon 2026-12-07 00:00, this has Mon 2027-02-01 00:00
  note: day-of-month and day-of-week are both restricted: classic cron runs when either matches, some libraries need both

SAME  0 9 * * MON-FRI
     Tue 2026-12-01 09:00, Wed 2026-12-02 09:00, Thu 2026-12-03 09:00, ...

1 of 2 expressions read differently.
```

- 第一行的起點後面接 `--tz` 名稱（例如 `from Sat 2027-03-13 00:00-05:00 America/New_York`）。
- `--install-js` 印的指令和 npm 的輸出都走 stderr，stdout 只留報告，`--json` 才能直接解析。
- 時間格式：`%a %Y-%m-%d %H:%M`；秒數不是 0 時加 `:%S`；`--tz` 不是 `UTC` 時再加時差，格式 `+HH:MM`（例如 `Sun 2027-03-14 03:30-04:00`）。
- 每組最多列前 3 次，還有更多就加 `, ...`；空清單印 `(no runs)`。
- 有 `first_diff` 的組，在時間那行下面加一行 `first differs at run N: A has <a>, this has <x>`（N 是索引加 1；`null` 印成 `nothing`）。這行一定要印，因為差異常常在第 3 次之後才出現：實測 `0 9 * * 1-5` 在 APScheduler 前 4 次都和其他函式庫一樣，第 5 次才變成星期六。
- 拒絕的組不列時間，改成每個函式庫一行：`     <名稱>: <error>`。
- `skipped:` 把相同 reason 的名稱用逗號合併，再以 `名稱 — reason` 顯示；不同 reason 用分號分隔。未安裝 Node 函式庫時簡寫成 `cron-parser, croner, cron — not installed; run: cron-twinread --install-js`，不重複安裝提示；沒有略過項目就印 `none`。JSON 的 reason 保留完整原文。
- 運算式在 `DIFF`／`SAME` 後原樣印出。

### JSON（`--json`）

```json
{
  "tool": "cron-twinread", "version": "0.1.0",
  "from": "2026-12-01T00:00:00+00:00", "tz": "UTC", "count": 5,
  "libraries": [{"name": "croniter", "status": "ok", "version": "7.0.0", "reason": null}],
  "expressions": [{
    "expr": "0 0 1 * MON", "status": "differ",
    "notes": [{"code": "day_fields_both_set", "text": "..."}],
    "groups": [{
      "label": "B", "libraries": ["apscheduler", "celery"],
      "kind": "fewer_runs", "kind_text": "skips runs A has",
      "runs": ["2027-02-01T00:00:00+00:00"], "errors": {},
      "first_diff": {"index": 0, "a": "2026-12-07T00:00:00+00:00", "x": "2027-02-01T00:00:00+00:00"}
    }]
  }],
  "summary": {"expressions": 2, "differ": 1}
}
```

- `libraries` 照標準順序，`status` 是 `ok` 或 `skipped`。
- 時間一律是換成 `--tz` 後的 ISO 8601，含時差。拒絕的組 `runs` 是 `null`，`errors` 是 `{名稱: 訊息}`；其他組 `errors` 是 `{}`。A 組和沒有 `first_diff` 的組，`first_diff` 是 `null`。

## 測試

- `tests/test_libs.py`：每個 `expected.json` 的案例，每個函式庫都跑一次（起點用案例的 `from`，沒有就用 `default_from`；時區用案例的 `tz`，沒有就 `UTC`；次數 5），比對 UTC 時間點或「拒絕」。Node 函式庫從 `tests/` 找，找不到 `node` 或函式庫時 skip 並寫原因。
- celery 參考做法：測試裡寫逐分鐘找 `is_due` 的版本，至少在 `dst_gap`、`dst_fold`、`first_monday` 上和實作比對。
- `tests/test_compare.py`：用合成資料測分組、組的順序、每一種差異類型、`first_diff`、每一種提示。
- `tests/test_cli.py`：結束碼 0、1、2、3；`0 0 1 * MON` 的文字輸出（版本那行除外）逐字比對；JSON 結構；`--libs` 名稱錯誤、時區錯誤、`--count 0` 都回 3；`--from` 沒寫時區時用 `--tz`。
- CI（`.github/workflows/test.yml`）：`ubuntu-24.04`，Python 3.11 和 3.13，Node 24，`npm ci --prefix tests --ignore-scripts`，`uv run pytest -q -rs`。這個環境每個函式庫都裝了，不應該有任何 skip。
- 發布（`.github/workflows/publish.yml`）：GitHub release 發布時，用 Trusted Publishing（environment `pypi`，`id-token: write`）上傳 PyPI，上傳前先跑測試。Actions 版本照抄：`actions/checkout@v7.0.1`、`actions/setup-node@v7.2.0`、`astral-sh/setup-uv@v10.4.2`、`pypa/gh-action-pypi-publish@v1.14.3`。

## Agent skill

`skills/cron-twinread/SKILL.md`（英文），frontmatter 有 `name` 和 `description`。內容：
- 什麼時候用：排程寫在一個函式庫、跑在另一個（例如從 Airflow 搬到 Celery beat、從 APScheduler 搬到 BullMQ）；運算式同時限制日期和星期；用數字寫星期；用 `L`、`W`、`#`、`?` 或 `@` 別名；排程時間落在當地 01:00～03:00 而時區有夏令時間。
- 怎麼跑：`uvx cron-twinread '<expr>' --tz <時區>`，要比 Node 函式庫先跑一次 `uvx cron-twinread --install-js`，或在已經裝了那些函式庫的專案資料夾裡執行。
- 怎麼讀結果和結束碼。
- 修正原則：以實際執行排程的那個函式庫為準，不要為了讓六個都一致而改寫；比較安全的寫法是用星期名稱（`MON-FRI`）、不要同時限制日期和星期、不要用 `7`、避開夏令時間切換的那一小時。

## README

英文。開頭一句話說明，接著用實際執行的輸出示範 `0 0 1 * MON`、`0 9 * * 1-5`、`30 2 * * * --tz America/New_York` 三個例子（**輸出要貼實際跑出來的，不可以手寫**），再寫安裝、選項、結束碼、`--install-js`、不支援的排程器（Kubernetes CronJob、GitHub Actions、systemd、Vixie cron）和原因、版本會影響結果。
