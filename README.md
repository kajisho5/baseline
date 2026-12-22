# baseline

> **2026-12-19 に配布を取りやめました。** 下は、作ったときの仕組みの説明です。`sync` ワークフローは実行しません。

kajisho5 の全リポへ、共通の決まりと設定を配るためのリポです。同じ決まりをリポごとに書き直さないために作りました。

## 配るもの

| 配るもの | 元のファイル | 配り先 |
|---|---|---|
| 共通の決まり | `rules/common.md` | 各リポの `AGENTS.md` の中の、目印で挟んだ区画 |
| `CLAUDE.md` | `templates/CLAUDE.md` | 無いリポにだけ置く（`@AGENTS.md` の1行） |
| Dependabot の設定 | `templates/dependabot.yml` | ワークフローがあって設定が無いリポにだけ置く |

各リポの `AGENTS.md` は、次の区画の中だけが書き換わります。区画の外は変わりません。

```
<!-- baseline:start -->
（共通の決まり）
<!-- baseline:end -->
```

`AGENTS.md` が無く `CLAUDE.md` だけがあるリポは、`CLAUDE.md` を `AGENTS.md` に改名してから区画を足します。本文は変えません。`AGENTS.md` と `CLAUDE.md` の両方に本文があるリポは自動では触らず、結果の表に「手作業」と出します。

## 使い方

- **決まりを変える**：`rules/common.md` を直してマージし、[sync ワークフロー](https://github.com/kajisho5/baseline/actions/workflows/sync.yml)を「Run workflow」で実行します。差分のあるリポに PR が出ます。
- **配布先を足す**：`repos.txt` に `owner/repo` を1行足します。
- **手元で1リポだけ試す**：`python3 scripts/sync.py apply リポのフォルダ --check`

## 初回だけ（SYNC_TOKEN の登録）

ほかのリポへ PR を出すためのトークンを1つ登録します。

1. https://github.com/settings/personal-access-tokens/new を開く
2. 「Token name」に `baseline-sync`、「Repository access」で「All repositories」を選ぶ
3. 「Permissions」の「Repository permissions」で、「Contents」と「Pull requests」を「Read and write」にする
4. 「Generate token」を押し、表示されたトークンをコピーする
5. https://github.com/kajisho5/baseline/settings/secrets/actions/new を開く
6. 「Name」に `SYNC_TOKEN`、「Secret」にトークンを貼り、「Add secret」を押す

## テスト

```
python3 -m unittest discover -s tests -v
```
