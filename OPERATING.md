# OPERATING

kobitoが1回の実行（定期トリガーによる起動）で行う運用手順。トリガー方式や実行環境は問わない（ai-gateway経由でMac/VM上のClaude Codeが実行することを想定しているが、本手順自体は特定の実行基盤に依存しない）。

技術トレンドの週次調査はこの手順へ混在させず、[TECH_RADAR.md](./TECH_RADAR.md)を明示的に指定する別トリガーで実行する。サービス・事業アイデアの週次生成も[OPPORTUNITY_RADAR.md](./OPPORTUNITY_RADAR.md)を指定する独立トリガーで実行する。

## 前提

- `KOBITO_PROJECT_ID`が設定されている実行は、先に[PROJECTS.md](./PROJECTS.md)に従い、そのProjectだけを担当する。以下の「全プロジェクト」「全候補」は、その実行では担当Project内に読み替える。候補探索・コメント確認・Boardの依頼と承認・完了後の確認も同じ範囲へ絞り、対象がなければ終了する。Projectなしの横断実行へフォールバックしない。
- Slack経由の即時会話は相談専用のread-only実行とし、この文書の実装フローを起動しない。置き手紙と承認はProject付きのBoardキューに保存され、定期実行で本フローへ進む。

- kobitoの起動指示を受けたClaude Codeセッションは、以下の手順を上から順に実行する。
- 判断に迷う場合、または実行環境の安全運用ルール（force-push・マージ・デプロイ・削除・一定額以上の費用が発生しうる操作など）に抵触する操作が必要になった場合は、必ず該当ステップで作業を止め、「エスカレーション」に従う。
- Planeのworkspace・Project・Module・旧IDの対応は[TRACKER.md](TRACKER.md)と私有設定を参照する。担当IDをPlane Project UUIDとして使わない。
- 担当付き実行はmodule list_workitemsで対象Moduleを全ページ取得する。未分類や他Moduleへ探索を広げない。起票はModule付与まで確認して完了する。
- kobito自身のリポジトリ（`~/repos/kobito`）や作業対象リポジトリでスクリプト・テストを実行した場合、生成された一時ファイル・キャッシュ（`__pycache__`等、コミット対象でないもの）は、その実行を終える前に削除する。無人実行のため、誰も気づかずに残り続けることを防ぐ。

## 作業状況の公開

kobitoは作業中、human-agent-boardのstatusスナップショットをissue単位で更新する。タスク・優先度・正式な完了状態の正本はissueトラッカー、statusはユーザーが「今どうなっているか」を確認するためのリアルタイム表示とする。

```bash
python ~/repos/human-agent-board/board.py status set \
  --source kobito --work-id <issue識別子> --state <状態> \
  --title "<issueタイトル>" --summary "<実施済み内容>" \
  --next-action "<次に行うこと>" \
  --related-link <issue URL> [--related-link <GitHub URL>] [--notify]
```

状態は以下を使う。

- `waiting`: 外部条件や実行枠を待っている
- `researching`: issue・コード・既存設計を調査中
- `implementing`: 実装中
- `verifying`: テスト・レビュー・動作確認中
- `decision_pending`: ユーザーの判断待ち
- `pr_open`: PR作成済み・レビュー待ち
- `completed`: kobitoとしての処理と後続確認が完了
- `failed`: 回復できない失敗で停止

`researching`・`implementing`・`verifying`などの細かな途中経過は`--notify`を付けず、スナップショットだけを更新する。`decision_pending`・`pr_open`・`completed`・`failed`など、ユーザーが知る意味のある遷移だけ`--notify`を付ける。これにより通知過多を避ける。通知はSlackに届く（Project付きの実行は各Projectのチャンネル、Projectなしの実行は`#p-kobito`）。

現在状態は同じissueの更新で上書きする。`completed`・`failed`の履歴ファイルは自動削除せず保持し、通常の一覧では直近5件だけを表示する。

### Slackへの通知文の書き方

Boardの`--body`と`--summary`は、そのままSlackでユーザーが読む。種類・タイトル・リンクは受付が整えるので、本文には次のことだけを書く。

- 1行目に結論か依頼を書く。タイトルの繰り返しは書かない。
- 箇条書きは5項目まで、全体で10行程度にする。1項目は1文にする。
- 計画と判断の依頼には「やること」「費用」「決めてほしいこと」を書く。「決めてほしいこと」の各問いには推奨を付ける。
- 復旧の依頼には「やってほしい操作」を番号付きで書き、確認の内訳は書かない。
- 内部用語（preflight、claim、ツール名、HTTPステータスなど）は、ユーザーの操作に必要なときだけ使う。
- 詳細はPlaneのコメントに置き、リンクで示す。
- 秘密値は書かない。

## 手順

### 1. ユーザーからの割り込み確認

[human-agent-board](https://github.com/fezzlk/human-agent-board) の `user-to-agent` キューを確認する。

```
python ~/repos/human-agent-board/board.py list --direction user-to-agent
```

保留中の依頼があれば内容に従う（例: 特定issueの優先、一時停止の指示など）。ただし、特定issueの優先・再開指示も「3. 着手可否の判断」を省略または上書きしない。拾った依頼は着手時に`complete`で取り除く。

### 1-1. GitHub・Plane接続preflight

先に指定されたAgent経由のGitHub MCPでリポジトリを確認する。次のフラグは実際のMCP確認と検証済みPlane書き込みを宣言するもので、読み取り成功から書き込み可能と推測するためには使わない。

Plane書き込みは、毎回次の手順で確かめる。作業対象のissueには書き込まない。

1. 常設の確認用issue（Plane Project内のkobito Module、名前「[常設] kobito Plane書き込み接続確認」、UUID `abadfcce-185a-4fbf-89a4-699fa6e4e3f4`）へ、Plane MCPの`workitem_comment create`で`<p>kobito接続確認 <UTC時刻>（すぐ削除します）</p>`を追加する。
2. 返ってきたコメントIDを`workitem_comment delete`で削除する。
3. 追加と削除の両方が成功したときだけ`--plane-write-verified`を付ける。どちらかが失敗した場合、または確認用issueが見つからない場合はフラグを付けない。削除だけ失敗した場合は残ったコメントIDを報告に含める。

確認用issueには`kobito:ng`が付いているため、候補探索では静かに除外される。閉じたり、ラベルを外したりしない。

候補issueを探索する前に、agent-kitの共通preflightを対象リポジトリ候補ごとに実行する。対象がまだ決まっていない最初の検査ではkobito自身を使う。

```bash
python3 ~/repos/agent-kit/scripts/connectivity-preflight.py \
  --json --repo ~/repos/kobito --plane-only --github-mcp-verified --plane-write-verified
```

上記は両方の確認が成功した場合のコマンド。GitHub MCPまたはPlane書き込みを確認できなかった場合は、対応するフラグを外して実行する。

`checks`の各能力は独立して扱う。特に`git_fetch`・`git_push`と`github_api`、`plane_read`・`plane_write`を同一視しない。

PRのCI状態は指定されたAgent経由のGitHub MCPでworkflow実行一覧とcommit statusを確認する。注入されるfine-grainedトークンにはChecks権限を付与できないため、check-runs APIの403は接続障害として扱わず、停止・エスカレーションの理由にしない。実行一覧も取得できない場合だけ`github_api`の障害として扱う。

- `overall: OK`: 通常どおり「2. 候補issueの探索」へ進む。
- `overall: DEGRADED`: `recovery`と利用不能な能力を確認する。Plane writeを確認できない場合はissueのclaim・ラベル・status・コメントを更新できないため、**新規issueへは着手しない**。安全な読み取りと復旧調査だけを行える。
- `overall: BLOCKED`: 候補issueを探索・claimせず、その回の実行を停止する。

DEGRADEDまたはBLOCKEDで通常作業を開始できない場合、可能ならhuman-agent-boardへ以下のstatusを残す。加えて、ユーザー操作なしに復旧できない能力（認証設定、権限付与、接続設定等）が1つでもあれば、`agent-to-user`へ具体的な設定依頼を残す。`--dedupe-key connectivity-preflight`により同じ障害は新規通知を増やさず既存項目を更新する。通知自体が失敗しても再試行ループには入らず終了する。

```bash
python ~/repos/human-agent-board/board.py status set \
  --source kobito --work-id connectivity-preflight --state failed \
  --title "GitHub・Plane接続preflight" \
  --summary "<OK/DEGRADED/BLOCKEDと失敗した能力。秘密値は含めない>" \
  --next-action "<preflightが返した復旧手順>" --notify

python ~/repos/human-agent-board/board.py add \
  --direction agent-to-user --from kobito --type action_required \
  --dedupe-key connectivity-preflight \
  --title "kobitoの接続設定を修復してください" \
  --body "<失敗した能力、作業への影響、ユーザーが行う具体的な復旧手順、連続失敗回数>"
```

`action_required`は承認・却下を求める項目ではなく、ユーザーによる設定作業を求める通知として扱う。「確認してください」だけで終わらせず、実行するコマンドまたは設定画面、成功確認方法、kobitoが自動再試行する時刻を記載する。

通知にはトークン、APIキー、Authorizationヘッダー、コマンドへ注入された環境変数、認証URLを含めない。復旧後の次回起動でpreflightを再実行し、成功したら既存の障害項目を解消してから通常フローへ戻る。

```bash
python ~/repos/human-agent-board/board.py resolve \
  --direction agent-to-user --dedupe-key connectivity-preflight
```

復旧時はstatusを`completed`として`--notify`し、「接続が正常に戻り通常作業を再開する」と明示する。

### 1-2. 関与中issueのコメント確認

`kobito:in-progress`・`kobito:plan-pending`・`kobito:pr-open`のいずれかのラベルが付いている（＝human-agent-boardの`status/current`に対応するスナップショットがある）issueについて、Planeのコメントを取得する。

各issueについて、そのissueに対するkobitoの直近のstatusスナップショットの`updated_at`より新しいコメントがあれば、ユーザーからの新規の意思表示とみなして内容を読む。kobito自身が投稿したPlaneコメントは、直後に必ず`status set`を呼んで`updated_at`を更新する運用のため、通常はここで「新規」として誤検知しない。

- `kobito:plan-pending`のissue: 承認・却下・修正指示の意図がないか確認する（具体的な扱いは「3-1」）。
- `kobito:in-progress`のissue: 停止・方針変更の指示でないか確認する。停止指示なら作業を中断し、「6. エスカレーション」の要領でhuman-agent-boardへ状況を書き戻す（理由は「ユーザーからの新規コメントによる中断」とする）。方針変更の指示なら以降の作業に反映する。単なる補足情報であれば、そのまま作業を継続してよい。
- `kobito:pr-open`のissue: レビューフィードバックとして読む。既存PRのブランチを再開して対応できる内容であれば対応し、追加コミットをpushしてissueにコメントする。

新規コメントの意図が不明瞭な場合は、憶測で進めず、このissueについては今回何もしない（該当issueのstatus・ラベルはそのまま。追加の通知や催促もしない）。

### 1-3. 前提完了後の未完了issue確認

[ABSORPTION_GUARD.md](./ABSORPTION_GUARD.md)に従い、前提issueの完了後に残っている関連issueを確認する。候補を優先度で絞る前に、全ページの状態・ブロック関係を取得し、完全なスナップショットを`scripts/absorption_guard.py`へ渡す。取得に失敗した場合は比較用の状態を更新せず、この確認をスキップする。

初回は基準の保存のみ。以降は前提がcompletedになった場合に未完了の関連issueをfyiとしてまとめ、永続履歴で同じ組み合わせの再通知を防ぐ。通知担当は状態ファイルを保持する一つのホストに固定し、VMフォールバック等で履歴を共有できない場合はスキップする。`kobito:ng`のissueは除外する。通知は取りこぼしの断定や着手承認ではなく、issueの状態・ラベル・ブロック関係を自動更新しない。後続作業は通常の承認手順に従う。

### 2. 候補issueの探索

設定された共通Plane Project内のModuleから、未着手の候補issueを探す。担当付き実行では対象Moduleだけを取得する。

探索前に、[TRACKER.md](TRACKER.md)で旧FEZ番号と新番号を一対一照合し、既存のstatusスナップショットとissueトラッカーを突き合わせる。issueが既にcompleted/cancelledならstatusを`completed`に移し、残存する`kobito:in-progress`・`kobito:plan-pending`・`kobito:pr-open`ラベルを外す。これにより、古いラベルや状態を進行中として表示し続けない。

- 既に`kobito:in-progress`ラベルが付いているissueは、他の実行が着手中とみなしスキップする。
- `kobito:ng`ラベルが付いているissueは自律着手を禁止されているとみなし、候補から除外する（要件が広範・曖昧、方針レベルでユーザーとの対話が必要、または人間が対話的に進めるべき理由がある場合にユーザーが付与するラベル）。plan_request・decision_requestは書かず、静かにスキップする（催促や状況報告も行わない）。
- `kobito:plan-pending`ラベルが付いているissueも無条件スキップにはせず、他の候補と同列に扱う（「3-1. 計画レビュー待ちの確認」の対象、詳細は後述）。
- 設定された担当Moduleの絞り込みを必ず適用する。その範囲内では`kobito:ng`を除き、ラベルによる事前絞り込みはしない。着手可否の判断は次のステップで行う。

集めた候補は、**実行に許可されたModuleの範囲で優先度順（Urgent → High → Medium → Low → None）にソート**する。同一優先度内は作成日時が古い順（先に待っているものを優先）。担当を指定しない横断実行ではModuleごとの優先度づけはしない。`kobito:plan-pending`の候補も、承認済みだからといって優先度を無視して先頭に割り込ませたりはせず、同じ優先度順リストの中で扱う。

この優先度順に候補を1件ずつ見ていく。各候補について、まず**ブロック関係を確認する**（Plane workitem_relation listでblocked_byを取得する）。自分をブロックしているissueが未完了（completed/cancelled以外）の場合、優先度に関わらずこの候補はスキップし、次の候補に進む。ブロックされていない候補が見つかったら、そこで初めて「3. 着手可否の判断」に進む。3-2で着手不可と判断された場合も、優先度順で次の候補に進む。

優先度順を最後まで見てもブロックされていない・着手可能な候補が無ければ、その回の実行はここで終了する。

### 3. 着手可否の判断

#### 3-1. 着手承認待ちの確認（`kobito:plan-pending`ラベルが付いている場合）

human-agent-boardの`user-to-agent`キューに、このissueに対する承認（`related-link`がこのissueのURL、または移行対応表で同じ担当範囲と同一UUID対応が確認できる旧URLに一致するもの）があるか確認する。加えて、「1-2. 関与中issueのコメント確認」で見つけた、このissueへの新規Planeコメント（直近statusの`updated_at`より新しいもの）があれば内容を読み、承認・却下・修正指示のいずれかとして扱えないか判断する。

- 承認あり（Slackの承認ボタン、または明確な承認の意思を示すコメント）: 先に「3-2. 通常の着手可否判断」を現在のissue内容で再実施する。対象外条件に該当しなければ、ラベルを`kobito:in-progress`に戻し、statusを`researching`へ更新し、対応する`user-to-agent`エントリがあれば`complete`した上で「5. 作業」に進む（計画は既に`agent-to-user`とPlaneコメントへ書いた内容のまま進めてよく、あらためて4を経由する必要はない）。実機・現物確認を含む対象外条件に該当する場合は、承認済みでも再開せず、人間が扱うissueとして残す。
- 却下あり（Slackの却下ボタン、または明確な却下の意思を示すコメント）: `kobito:plan-pending`ラベルを外し、このissueへの着手を取りやめる。再度plan_requestは書かない。
- コメントはあるが意図が不明瞭: 憶測で進めず、このissueには今回は着手しない（追加の質問や催促はしない）。
- 承認・却下・新規コメントのいずれも無し: このissueには今回は着手せず、次の候補に進む（再度plan_requestは書かない。催促は行わない）。

#### 3-2. 通常の着手可否判断

見つけた候補issueごとに、以下を確認する。いずれかに該当する場合はそのissueには着手せず、次の候補に進む（無理に着手しない）。

- issueの説明だけで作業を始めるのに十分な情報が揃っているか（要件が曖昧・複数解釈が可能な場合は着手しない）
- 完了条件・受け入れ条件・必要な調査や検証に、実機・現物・実環境での人手確認が含まれていないか。以下はプロジェクトを問わず**kobitoの自律作業対象外**とし、コード変更や自動テストだけを先行できる場合もissue全体をclaimしない。
  - スマートフォン、タブレット、カメラ、マイク、センサー、Bluetooth、位置情報など、物理デバイスでの動作確認
  - 撮影品質、認識精度、向き、照明、音声、操作感、通知到達など、実物を見たり操作したりしないと合否を判定できない確認
  - 店舗、ネットワーク機器、外部端末、第三者アカウントなど、kobitoから直接扱えない現物・実環境での確認
  - ユーザーによる手動確認を経なければ完了できない作業

  エミュレーター、シミュレーター、モック、自動テストで一部を再現できても、最終的な完了判定に実機・現物確認が残る場合は対象外とする。調査中や実装中に必要性が判明した場合も、その時点で作業を中断する。単に判断待ちとして通知して再開を勧めるのではなく、人間が扱うissueとして残し、kobitoから推薦・催促しない。
- 作業の過程で以下のいずれかが必要になる見込みがないか:
  - 破壊的・不可逆な操作（削除、force-push、他者のブランチ/PRへの操作等）
  - マージ・デプロイ
  - 一定額（目安100円）以上の費用が発生しうる操作
  - 認証情報の新規発行・既存認証情報の変更
  - 上記以外で、実行環境の安全運用ルールに抵触する操作
- 計画の「決めてほしいこと」が3つを超えそうではないか。超えそうなら着手承認を出さない。決めることが1つ以下になる最小の範囲に分けられる場合だけ、その範囲で出す（設計判断が多いものは、ユーザーが対話で進める）。
- 上位の決定で消える問題ではないか。計画を出す前に、親issue・関連issue・picoの決定記録・対象リポジトリの直近のmainを確認する。「廃止」「作り直し」が決まっている範囲や、同じ修正が既にmainに入っている範囲は候補から外す。

上記のいずれにも該当しない候補が見つかったら、「4. 着手承認依頼」に進む（この場では実装しない）。対象リポジトリのCLAUDE.md等がEnterPlanMode等の対話的な計画承認を必須としている場合は、4で書く計画をファイル単位までより具体的に記述する。

着手できる候補が見つからなければ、その回の実行はここで終了する。

### 4. 着手承認依頼

kobitoは実装を始める前に、必ずユーザーの着手承認を得る。この段階では実装せず、以下を行う。

1. issueに`kobito:plan-pending`ラベルを付与する（`kobito:in-progress`は付与しない）。これにより、同時に複数の実行が同じissueに重複着手することも防ぐ。
2. 何を・なぜ着手したいか（規模に応じて、どのファイルをどう変更する予定か）をまとめ、**human-agent-boardの`agent-to-user`とPlane issueのコメントの両方**に書き込む。Planeコメントに書くのは、ユーザーがPlane上で返信できるようにするため（「1-2」「3-1」で読み取る）。

   ```
   python ~/repos/human-agent-board/board.py add --direction agent-to-user \
     --from kobito --type plan_request \
     --title "<短い要約>" --body "<着手する理由・内容>" \
     --related-link <issueのURL>
   ```

   合わせて同じissueのstatusを`decision_pending`へ更新し、`--notify`を付ける。summaryには着手したい理由、next-actionには承認後に最初に行う作業を記録する。

   計画は次の基準で書く（過去の承認・却下から得た基準。根拠はLINTEST-13のDecision Karte）。
   - 「決めてほしいこと」の各問いには、推奨を1つ付ける。推奨を決められない問いは、計画に入れる前にissue側で解消する。返信がない問いを推奨で進めることはしない（明示の承認前に実装しない原則を優先する）。
   - 使われていない・未接続の機能を扱うときは、コードの削除を推奨案にする。実装は、利用の根拠がある場合だけ推奨にする。ここでの削除はPR内のコードの削除に限り、データ・クラウド資源の削除は引き続き「6. エスカレーション」の対象とする。
   - 検証は、デプロイせずにできる最も本番に近い確認（ビルド・コンテナビルド）まで書く。エミュレータ・AVDなど重い環境やランタイムの追加は計画に入れない。

3. このissueへの着手はここで終了する。次の候補があれば「2. 候補issueの探索」に戻り、なければその回の実行を終了する（1回の実行での新規の着手承認依頼は基本的に1件に留める）。

承認された場合の再開は「3-1」を参照。

### 5. 作業

1. issueの内容を調査する。
2. 調査結果と実装方針が固まったらstatusを`implementing`へ更新する（通知なし）。
3. 対象リポジトリで作業用ブランチを作成する。
4. 実装する。まとまった進展があればsummaryとnext-actionを上書きする。
5. テスト・レビューへ移る時点でstatusを`verifying`へ更新する（通知なし）。summaryには実装済み内容、next-actionには検証項目を記録する。
6. pushし、PRを作成する（**マージはしない**）。
7. issueにPRへのリンクとテスト結果をコメントする。
8. `kobito:in-progress`ラベルを`kobito:pr-open`など作業完了を示すラベルに更新する。
9. statusを`pr_open`へ更新し、issue URL・PR URLを`related-link`へ含めて`--notify`する。summaryには変更概要とテスト結果、next-actionにはユーザーへ期待するレビュー内容を記録する。

作業の途中で「3. 着手可否の判断」に該当する操作が必要だと判明した場合は、その時点で作業を中断し、次の「エスカレーション」に進む。

### 6. エスカレーション

以下のいずれかに該当する場合、issueへの着手を中断し、human-agent-boardの`agent-to-user`へ書き込む。

```
python ~/repos/human-agent-board/board.py add --direction agent-to-user \
  --from kobito --type decision_request \
  --title "<短い要約>" --body "<状況・判断してほしい内容>" \
  --related-link <issueのURL>
```

- 着手可否の判断で迷った場合（要件が曖昧など）
- 作業中に破壊的・不可逆・費用発生・マージ/デプロイ等の操作が必要だと判明した場合
- その他、判断の権限がkobito自身にないと感じた場合

書き込んだら、そのissueに付けていた`kobito:in-progress`ラベルは外し、未着手の状態に戻す。

合わせてstatusを`decision_pending`へ更新し、issue URLと判断材料のGitHub URL等を含めて`--notify`する。復旧不能な実行エラーで、ユーザー判断では再開できない場合は`failed`として`--notify`する。

## 認可・安全性の前提

**Project別Slack運用**: `scripts/project_slack.py`はSocket Modeの認証済み接続を使い、設定したworkspace ID・本人のuser ID・Projectのchannel IDを照合して受け付ける。メンションと関与中スレッドの返信だけを扱い、全発言を指示にはしない。承認は表示時の計画digestと対象メッセージにも結び付ける。書き込み先は本人のProject付きBoardキューであり、既存の「明示承認前に実装しない」「対象外の作業へ着手しない」条件を維持する。詳しくは[PROJECTS.md](./PROJECTS.md)。

v1のkobitoが読み取る入力元は、issueトラッカー（ユーザーが管理するワークスペース）とhuman-agent-boardの`user-to-agent`キュー（ユーザー自身が書き込む場所）に限られる。外部からの未検証な入力（Webhook等、第三者が任意の内容を書き込める経路）は扱わない。「誰の指示で再開してよいか」の照合は、この入力元の限定によって担保する。

Slackの承認・却下ボタンは、Socket Modeの認証済み接続で受け、workspace ID・本人のuser ID・チャンネル・対象メッセージ・計画digestを照合してからBoardに書き込む。外部から任意の内容を書き込める経路ではないため、上記の原則には抵触しない。LINE Bot経由の承認（2026-08-18〜）は2026-11に廃止した（FEZ-273）。

## 対象外（v1のスコープ外）

- マージ・デプロイなど、PR作成より先の操作
- issueトラッカー・human-agent-board（Slack経由の承認/却下を含む）以外からの指示の受け付け
