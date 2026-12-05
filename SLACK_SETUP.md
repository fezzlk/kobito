# Planeと既存Slackの接続

Planeの共通Project内のModuleと、既存のSlackチャンネルを[TRACKER.md](TRACKER.md)のUUID対応で結び付ける。
受付とSlackアプリは既存の1つを利用する。PlaneのネイティブSlack連携や新しい有料プランは前提にしない。

## 稼働設定

`~/.config/kobito/projects.json`のversion=1を維持し、`tracker`にprovider=plane、workspace、共通project_id、aliases_file、credential_commandを設定する。
各担当のid・repo・channel_id・enabled・work_enabledを維持し、plane_module_idとplane_urlを追加する。
表示名での推測や、担当IDをPlane Project UUIDとして渡す処理を避ける。

既存のLinear設定からは、検証済みのModuleとIssue対応のJSONを`migrate_plane.py`に渡し、候補ファイルへ生成してレビューする。
対応Moduleがない担当は作業を有効にしない。旧Boardの承認待ちやstatusを削除しない。
新規担当を追加する場合は次を使う。有効化は登録と分ける。

```sh
python ~/repos/kobito/scripts/project_slack.py register \
  --project-id <担当ID> --repo <repo名> --name <表示名> \
  --plane-url https://app.plane.so/<workspace>/projects/<Project-UUID>/modules/<Module-UUID>/
```

チャンネルの自動照合はブックマークにある正確なModule URLを使う。旧チャンネルのバインドはそのまま保持できるので、移行だけを理由にチャンネルを作り直さない。

## サービス用のPlane認証

Plane APIキーは所有者と同じ全権限を持ち、読み取り専用キーにはできない。作成・接続時に本人の承認を得る。
キーの実値を会話・設定ファイル・MCP設定へ貼らず、同じサービスPythonで`plane_credentials.py setup --config <候補設定>`を起動し、ワンタイムのMac内フォームからKeychainへ保存する。
フォームは127.0.0.1にだけ公開され、同じOriginとワンタイムURLのPOSTだけを受け付ける。アクセスログにキーを残さない。

`credential_command`は、同じPythonで`plane_credentials.py get --account <workspace>`を実行する引数配列にする。getの出力は認証ヘッダーへ渡すパイプ専用で、端末へ表示しない。
Keychainがロック・拒否の場合は処理を止めて依頼を保持する。既存のエントリを無断で上書きしない。
Slack・AI Gateway用の既存secrets.envは保持し、Planeのキーをそこへ追加しない。

## テスト・切り替え

- テストではFake Slackを使い、実チャンネルへテスト投稿を送らない。
- 設定・受付DB・Board記録を退避し、既存work lockが空であることを確認する。
- aliases_fileを先に配置し、設定を原子的に切り替える。担当の有効範囲を維持して受付を再起動する。
- 旧承認・旧優先度ボタンと新しいPlane URLが同じIssue・Moduleへ解決するか確認する。
- 実接続確認はkobito:ng・Cancelledの検証Issueで行い、再読後にアーカイブする。
- Codex/Claudeの通常のMCP接続と、Slack受付のサービス認証は別に確認する。

既存のSlackアプリ権限、本人IDによる受付、read-only即時会話、置き手紙、承認digest、重複受信防止の設計は[PROJECTS.md](PROJECTS.md)を参照する。
