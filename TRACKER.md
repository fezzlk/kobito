# Planeの担当範囲と移行ID

タスク状態の正本はPlane。個人開発は1つのProjectの中をModuleで分類する。
接続先は`~/.config/kobito/projects.json`の`tracker`を参照し、表示名やSlack本文から選ばない。

| 値 | 意味 |
| --- | --- |
| `projects[].id` / `KOBITO_PROJECT_ID` | 既存の担当ID。BoardとSlackの承認・スレッドの範囲を維持する論理ID |
| `tracker.workspace` | Planeのworkspace slug |
| `tracker.project_id` / `KOBITO_PLANE_PROJECT_ID` | 共通のPlane Project UUID |
| `projects[].plane_module_id` / `KOBITO_PLANE_MODULE_ID` | その担当が操作できるModule UUID |
| `tracker.aliases_file` | 旧FEZ番号・旧UUIDとPlane UUID・番号・Moduleの一対一対応表 |

## MCPでの作業

1. `workspace retrieve`で接続先を確認する。担当付き実行では`module list_workitems`に設定済みのProject UUIDとModule UUIDを渡し、全ページを読む。
2. 関係は`workitem_relation list`の`blocked_by`を使う。`parent`や`relates to`をブロック関係に代用しない。前提が`completed`または`cancelled`以外なら着手しない。
3. 旧FEZ番号やURLの参照はaliases_fileで解決する。`scope_id`が担当IDに一致し、元UUIDの`external_id`が一致することを確認する。新番号と旧番号のBoard statusを両方照合する。
4. 承認待ちの本文やURLを一括置換しない。承認は同一タスク・同一担当範囲・同一計画digestのまま確認する。対応不明の承認は保持し、そのタスクの新規着手を止める。
5. 起票は対象Moduleを付与して完了。MCPの`workitem create`にModule指定がない場合は、作成UUIDを`module manage_workitems(add_ids=...)`へ渡して再取得する。Module未設定のIssueを担当付きworkerが拾わない。失敗時に存在を調べず再起票しない。
6. 状態名は任意なのでgroupを確認する。終了groupは`completed`・`cancelled`。Duplicateも設定されたgroupで判断する。

Markdown本文をそのまま`description_html`へ渡すと、リンク先や`<name>`等が失われる。
HTML無効のMarkdownレンダラーでHTMLへ変換し、コード内を除くブロック間の余白だけを除去する。
反映後は再取得し、リンク先・コード・表を照合する。

## Slackの優先度ボタン

`priority-digest`の入力は、Planeの`id`（UUID）、`identifier`、`project_id`（共通Project UUID）、`title`を持つJSON配列。
`project`は表示用のModule名。URLは設定から生成する。各ボタンはworkspace・Project・Issue UUIDに固定される。
旧ボタンは検証済みの移行対応がある場合だけPlaneへ適用し、未対応の場合は依頼を失敗状態で保持する。
Plane運用中にLinearへの書き込みへフォールバックしない。

サービスのAPIキーは所有者の全権限を持つ。`tracker.credential_command`にはKeychainヘルパーの引数配列のみを入れる。
キー値をソース、設定、MCP設定、ログや会話へ置かない。`plane_credentials.py get`はパイプ専用であり、表示目的で直接実行しない。
同じサービスPython実行ファイルで`setup`と`get`を行い、Keychainの作成アプリへの信頼を利用する。
ロック・拒否時はバックグラウンドの認証UIを出さず失敗し、処理を保持する。

## 構成の移行

`migrate_plane.py`は検証済みModuleとIssue対応のエクスポートから、新しい設定と対応表を別ファイルへ生成する。
稼働設定は変更しない。担当ID・チャンネル・有効フラグを保持し、対応Moduleのない有効workerがあれば中断する。
既存のstudy-karteのように作業停止中の旧担当は会話設定を残し、`tracker_unavailable`を付ける。

切り替え時は既存work lockが空であることを確認して、設定・受付DB・Board記録を退避する。
対応表を先に配置してから設定を置き換える。新しい受付の動作確認後に既存の有効範囲で再開する。
旧参照のある承認待ちや実行中worktree・PRを削除しない。
Free移行後の動作や、今回含めないアーカイブ・コメント・添付の移管は、完了したと仮定しない。
