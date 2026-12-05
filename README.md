# kobito

Planeの接続先・担当Module・旧FEZ番号の扱いは[TRACKER.md](TRACKER.md)を参照する。

Plane等のissueトラッカーを定期的に自律実行で消化し、判断が要る場面だけ人間に通知して介入を仰ぐワーカー。

「小人と靴屋」の童話（人が寝ている間に小人が勤勉に仕事をしておく）のモチーフで、不在中も自律的に作業が進む状態を目指す。

判断・確認が必要な場面は [human-agent-board](https://github.com/fezzlk/human-agent-board) 経由でユーザーへエスカレーションする。連携先はPlaneに限定しない。

作業中はissue単位の状態（調査中・実装中・検証中・判断待ち・PR待ち等）をhuman-agent-boardへ上書きし、重要な状態遷移だけSlackへ通知する（Projectごとのチャンネル、Projectなしは`#p-kobito`）。タスク・優先度・正式な完了状態の正本はissueトラッカー、human-agent-boardの状態はリアルタイム表示用のスナップショットとする。

## 実行手順

各Plane Moduleに対応する既存Slackチャンネルを、その担当kobitoとの窓口にする運用は[PROJECTS.md](./PROJECTS.md)を参照。メンションでの即時相談と、定期実行で拾う「置き手紙」を両方扱う。チャンネルと担当Moduleの対応をkobitoの設定で明示し、担当・通知・会話の受付を結び付ける。導入と認証設定は[SLACK_SETUP.md](./SLACK_SETUP.md)に記載する。

kobitoが1回の起動で行う具体的な手順（issueの探索・着手可否判断・claim・作業・エスカレーション）は [OPERATING.md](./OPERATING.md) を参照。

週次の技術トレンド調査、全プロジェクトとの横断適合評価、学習提案、新規プロジェクト候補の蓄積は [TECH_RADAR.md](./TECH_RADAR.md) を参照。調査結果は共通Plane Project内の`Tech Radar` Moduleへ最大3件/週で保存し、通常のissue実装とは独立して実行する。

週次のサービス・事業アイデア生成は [OPPORTUNITY_RADAR.md](./OPPORTUNITY_RADAR.md) を参照。`Tech Radar`、全プロジェクト、既存issue、運用上の詰まりを横断し、本命・越境・ワイルドカードを原則1件ずつ共通Plane Project内の`Opportunity Radar` Moduleへ保存する。アイデアは自動実装せず、ユーザーが検証候補にしたものだけ次の計画へ進める。

週次の優先度未設定issue棚卸しは [PRIORITY_TRIAGE.md](./PRIORITY_TRIAGE.md) を参照。共通Plane Projectの全Moduleを横断して優先度が`None`のissueを集め、Slackのボタンからタップ1つでPlaneの優先度を設定できるようにする。

## 実行基盤

kobito自体は特定の実行基盤に依存しない設計だが、現状の運用では以下を想定している:

- **トリガー**: 定期実行の起点（cron等）が、実行環境へ「OPERATING.mdの手順に従え」という短い指示を送るだけの薄いトリガーとして動作する。
- **実行**: 実際の作業（issue調査・実装・PR作成・human-agent-boardとのやり取り）は、GitHub・issueトラッカー・human-agent-boardへの書き込み権限を持つ環境（例: 個人のリモート実行基盤）で行う。

個人運用における具体的な構成（どのトリガー・どの実行環境を使っているか）は https://github.com/fezzlk/pico の `projects/kobito.md` を参照。

設計の背景・決定の詳細も同ファイルを参照。
