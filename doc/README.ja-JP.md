# DebianAIgents (daig)

この README は次の言語でも読めます:\
[de-DE](README.de-DE.md), [en-GB](README.en-GB.md), [en-US](../README.md), [es-AR](README.es-AR.md), [es-ES](README.es-ES.md), [fr-FR](README.fr-FR.md), [he-IL](README.he-IL.md), [hi-IN](README.hi-IN.md), [it-IT](README.it-IT.md), [ko-KR](README.ko-KR.md), [pt-BR](README.pt-BR.md), [pt-PT](README.pt-PT.md), [ru-RU](README.ru-RU.md), [zh-CN](README.zh-CN.md)

## これは何か

Debian GNU/Linux サーバー上で、それぞれが独立したユーザーとして動くセルフホスト型の AI エージェントです。

各エージェントは、次のものを専用に持ちます:

- ホームディレクトリ
- crontab
- シェルアクセス
- メインの AI プロバイダーと任意の予備プロバイダー
- Samba 共有
- RAG（必要な場合）
- など

ウェブアプリ、Telegram、Discord、Slack、Mattermost、または X のダイレクトメッセージからアクセスできます。

## スクリーンショット

![DebianAIgents の画面](https://raw.githubusercontent.com/pymehackers/DebianAIgents/main/doc/screenshot.png)

## ドキュメントを読む

詳しくはこちら:

- [doc/MANUAL.ja-JP.md](MANUAL.ja-JP.md)：インストール、設定、使い方を学べます。
- [doc/CODE.ja-JP.md](CODE.ja-JP.md)：どのように作られているかがわかります（開発者と AI モデル向け）。
- チャンネルの導入手順: [Telegram](MANUAL.ja-JP.md#telegram), [Discord](MANUAL.ja-JP.md#discord-setup), [Slack](MANUAL.ja-JP.md#slack), [Mattermost](MANUAL.ja-JP.md#mattermost), [X](MANUAL.ja-JP.md#x).

