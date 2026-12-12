# 最適化コンパス / Optimization Compass

> 現実の問いを、定式化・候補・除外理由・可視化・根拠へつなぐOptimization Atlas。

Optimization Compassは、「最適化したい。でも、何をどう解けばいい？」という問いを、
構造化された問題・手法・実装・根拠データから整理するオープンソースプロジェクトです。
単一の万能rankingではなく、**何を試すか、なぜ除外するか、何を確認するか**を示します。

公開Atlasは**日本語を説明の主言語とし、英語の正式用語も見える・探せる**教材です。
`title_en`や英語の用語alias・略語は検索metadataであり、英語版記事の完備を意味しません。詳細は
[`ADR 0013`](docs/adr/0013-japanese-first-language-strategy.md)を参照してください。

**公開Atlas:** https://mryk814.github.io/optimization-compass/

## まず試す

- **条件がまだ曖昧:** [Diagnose](https://mryk814.github.io/optimization-compass/#/diagnose)
- **実例から考えたい:** [Problem Gallery](https://mryk814.github.io/optimization-compass/#/gallery)

一つのCaseから、次の流れを辿れます。

```text
現実の問い
  → decision variables / objective / constraints
  → 汎用最適化より先に確認する代替解法
  → candidate / conditional / excluded methods
  → representative implementation
  → Theater / Compare
  → failure・limitation・switch signal
  → source / evidence
```

Map、教材、可視化、比較は独立した目的地ではなく、問題を理解して判断するための道具として
同じcanonical knowledge baseから生成します。

## 現在のデータセット

<!-- BEGIN GENERATED DATASET FACTS -->
現在の公開データセットは **0.18.25** （2026-10-14 release）です。

| 項目 | 件数 |
|---|---:|
| Tables | 59 |
| Rows | 9,446 |
| Methods | 140 |
| Problem archetypes | 57 |
| Implementations | 65 |
| Sources | 178 |
| Example cases | 29 |
| Decision rules | 78 |
| Evidence links | 4,294 |

このブロックはrelease authorityと生成reportから生成します。手作業で件数を変更しません。
<!-- END GENERATED DATASET FACTS -->

ここでいうdataset versionは、知識データ配布全体のrelease identityです。site manifestや各JSONの
contract versionはデータ形状を独立に識別するもので、別のアプリreleaseではありません。

配布形式はSQLite、JSON / JSONL、CSV ZIP、Excel、SQL schema、release manifest / reportです。
完全配布ZIPは [GitHub Releases](https://github.com/mryk814/optimization-compass/releases) に置き、
版、download URL、byte数、SHA-256は
[`data/releases/catalog.json`](data/releases/catalog.json) で確認できます。0.13.0以降のreleaseでは、
Git treeの [`data/`](data/) に完全配布treeを追加せず、current releaseのcompact metadataと
catalogだけを保持します。

## 入口

| 目的 | 入口 |
|---|---|
| 問題条件を整理する | [Diagnose](https://mryk814.github.io/optimization-compass/#/diagnose) |
| 実問題から逆引きする | [Gallery](https://mryk814.github.io/optimization-compass/#/gallery) |
| 問題構造を俯瞰する | [Map](https://mryk814.github.io/optimization-compass/#/map) |
| 手法・概念を学ぶ | [Learn](https://mryk814.github.io/optimization-compass/#/learn) |
| アルゴリズムの動きを見る | [Theater](https://mryk814.github.io/optimization-compass/#/theater) |
| 条件を揃えて比較する | [Compare](https://mryk814.github.io/optimization-compass/#/compare) |
| Case・手法・根拠を横断検索する | [Search](https://mryk814.github.io/optimization-compass/#/search) |
| 根拠と欠落を確認する | [Sources](https://mryk814.github.io/optimization-compass/#/sources) / [Coverage](https://mryk814.github.io/optimization-compass/#/coverage) |

## 設計原則

- **problem-first** — 手法名より、解きたい問いと定式化から始める
- **alternative-first** — 求根、最小二乗、線形方程式、グラフ法、DPなどを先に検討する
- **exclusion wins** — 前提違反があれば、他の支持より除外を優先する
- **unknown is data** — 不明を勝手にyes / noへ補完しない
- **method != implementation** — 理論手法とライブラリ/APIを分離する
- **traceable** — 推薦理由をruleとsourceまで追跡可能にする
- **deterministic** — 同じ入力・同じデータ版から同じ結果を生成する
- **comparison needs context** — 初期値、budget、停止条件、oracle、parameter policyを明示する
- **no universal ranking** — 文脈のない総合scoreを手法選択の根拠にしない

## Authority

```text
編集可能な入力
  ├─ SQL migration / validated seed
  ├─ Markdown content
  ├─ Python registry / generator
  └─ TypeScript renderer
           │
           ▼
決定的なstaged build
           │
           ├─ released SQLite
           ├─ distribution files
           ├─ site data / search / Coverage
           └─ Trace / visualization artifacts
```

released SQLiteはruntime authorityですが、直接編集しません。生成物ではなく、監査可能な入力を修正します。
詳細は [`docs/architecture.md`](docs/architecture.md#authority-boundaries) と
[`AGENTS.md`](AGENTS.md) を参照してください。

## Quick start

### Optimization Atlas

```bash
cd site
npm ci
npm run dev
```

### REST API / CLI

```bash
uv sync --all-extras
uv run optimization-compass serve
uv run optimization-compass questions
uv run optimization-compass recommend examples/binary_linear.json
```

## Validation

普段の編集は、変更箇所に対応する最小のタスクだけを実行します。

```bash
uv run optimization-compass validate content
uv run optimization-compass validate gallery
```

スキーマ、推薦ロジック、生成器、実行可能問題、リリースを変更したときだけ、
`validate tier-b` / `validate tier-c` を使います。`main` に入れる前に、
`uv run optimization-compass select-validation-task --base-ref origin/main --format task` で選ばれたタスクを手元で `validate` してください。
PR向けのCIはなく、`main` へのpushと手動実行で、母艦PCのself-hosted runnerが「Main validation」
（変更面に対応する検証、site build、生成データのdrift確認、Pages artifactのローカル検証）を実行します。
Pagesへの自動upload・公開はありません。
詳しい入口は [`docs/adding-knowledge.md`](docs/adding-knowledge.md) を参照してください。

## Contributing

小さな文章修正や既存entityを使ったCase追加から始められます。

1. [`AGENTS.md`](AGENTS.md) — authority、禁止される直接編集、検証tier
2. [`docs/adding-knowledge.md`](docs/adding-knowledge.md) — 変更種類ごとのrecipe
3. [`CONTRIBUTING.md`](CONTRIBUTING.md) — source、license、DCO sign-off

公式documentation、公式repository、原論文、標準規格を優先します。Qiita / Zennは根拠として使用しません。

## Roadmap

現在は、新しい基盤の数よりも**完全に辿れるProblem journey**を増やすことを優先しています。

- [Problem-first product direction](docs/product-direction/problem-first-atlas.md)
- [Atlas深化の現行Epic](https://github.com/mryk814/optimization-compass/issues/43)
- 品質ゲート: [educational metadata E2E](https://github.com/mryk814/optimization-compass/issues/233) / [Not Found・keyboard E2E](https://github.com/mryk814/optimization-compass/issues/234) / [journey context E2E](https://github.com/mryk814/optimization-compass/issues/235)
- [Shape optimization](https://github.com/mryk814/optimization-compass/issues/134)
- [PDE / simulation-constrained optimization](https://github.com/mryk814/optimization-compass/issues/135)
- [Optimal control / robotics journey](https://github.com/mryk814/optimization-compass/issues/137)
- [Multi-fidelity / expensive simulator](https://github.com/mryk814/optimization-compass/issues/138)
- [Robust / stochastic / chance / DRO](https://github.com/mryk814/optimization-compass/issues/139)
- [Bilevel / complementarity / hybrid](https://github.com/mryk814/optimization-compass/issues/140)

完了済みのIssueは履歴として各Epicから参照し、この一覧には現在openの作業だけを載せます。

## License

- code・build tooling: [MIT](LICENSE)
- canonical/distributed structured data: [CC-BY-4.0](DATA_LICENSE)
- educational content・generated diagrams・Trace・screenshots: [CC-BY-4.0](CONTENT_LICENSE)

第三者sourceは元の権利条件に従います。詳細は [`NOTICE`](NOTICE)、
[`docs/licensing.md`](docs/licensing.md)、[`THIRD_PARTY_SOURCE_AUDIT.md`](THIRD_PARTY_SOURCE_AUDIT.md) を参照してください。

Optimization Compassは、候補選定、学習、前提整理を支援します。最適性、安全性、法令適合、
商用license、数値安定性を保証しません。重要な意思決定では実問題での検証と専門家reviewを行ってください。
