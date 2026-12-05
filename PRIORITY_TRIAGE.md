# 優先度の棚卸し

Planeの優先度未設定タスクを週1回集め、既存の`#p-kobito`からUrgent/High/Medium/Lowを選ぶ。通常の実装フローとは独立し、押しただけで実装を承認したことにはしない。

1. [TRACKER.md](TRACKER.md)と私有設定のworkspace・共通Projectを確認する。
2. Plane MCPで未アーカイブ・未終了・priority=noneのwork itemを全ページ取得する。PQLを使う前に`get_pql_reference`で構文を確認する。
3. 最大12件を次のJSON配列へ正規化し、標準入力で既存CLIへ渡す。`project_id`はPlaneの共通Project UUID、`project`は表示用のModule名。

```json
[{"id":"<Plane Issue UUID>","identifier":"<Project-prefix-number>","project_id":"<Plane Project UUID>","title":"<題名>","project":"<Module名>"}]
```

```sh
python ~/repos/kobito/scripts/project_slack.py priority-digest < <issues.json>
```

受付は本人・チャンネル・元メッセージ・一回限りのボタン情報を確認してから処理を保存する。
設定済みのPlane ProjectからIssueを読み、UUIDと番号を確認し、priorityだけを更新して再読する。
現在値が既に目的値なら再更新しない。応答が不明なら保存結果を読んでから再処理する。
接続失敗時は保存済みの依頼を保持し、Linearへ転送しない。

認証は`projects.json`の`tracker.credential_command`でKeychainから取得する。キーの実値は設定やSlackへ書かない。
旧Linearボタンは一対一の移行対応が確認できる場合だけPlaneへ解決し、対応不明なら更新を止める。
