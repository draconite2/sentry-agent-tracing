# Sentry Agent Tracing Challenge — rencana versi ringan

Disetujui Yusron 18 Des 2026. Deadline publish DEV: **28 Des 2026 14:59 WIB**
(27 Des 23:59 PST). Hadiah 3 × US$1.000 + DEV++ + badge. Postingan bahasa
Inggris, template resmi, tag `#sentrychallenge`, 1 entry solo.
Sumber: https://dev.to/challenges/sentry-2026-12-02

Syarat wajib entry:
- Agent mengirim traces ke Sentry: model calls, tool calls, token usage.
- Postingan memakai traces untuk menunjukkan setup, performa
  (latency/token/cost), apa yang salah, dan cara memperbaikinya.
- Screenshot traces dari dashboard Sentry di dalam postingan.
- Demo: video atau working link.
- Bonus: Conversations, broken tool calls, wasted tokens.

## Konsep agent (baru, dimulai dalam entry period 9–27 Des)

**Pasar Malam Stall-Keeper Agent** — agent Python kecil yang melayani pesanan
pelanggan pasar malam lewat tool calls lokal:
- `get_menu()` — daftar menu + harga
- `check_stock(item)` — stok bahan
- `quote_order(items)` — hitung total + promo
- `place_order(...)` — catat pesanan

Model: `deepseek-v4.1-flash-free` via API OpenAI-compatible 100milionseek
(gratis, kuota harian besar; connector `custom.100milionseek` sudah ada,
kredensial di Secure Vault — tidak pernah dicetak). Tool calls provider
terdokumentasi tapi belum teruji di connector; fallback: loop manual
JSON-action dari model (tetap model call + tool call nyata, token usage dari
field `usage` respons).

Kenapa konsep ini: orisinal (brand Pasar Malam Yusron), beda dari entry yang
sudah terbit (repo triage, rules auditor), tanpa data pribadi, demo gampang
(CLI run + repo GitHub publik).

## Bug/cost issue yang dirancang untuk ditemukan traces

Versi 1 (sengaja naif, realistis):
1. `get_menu()` mengembalikan katalog penuh (deskripsi panjang semua item)
   setiap panggilan, dan agent memanggilnya ulang tiap giliran →
   input token membengkak (wasted tokens, bonus).
2. `check_stock("sate sapi")` gagal karena nama di katalog
   "Sate Sapi Premium" (exact-match) → tool error + agent retry loop
   (broken tool call, bonus).

Versi 2 (fix):
1. Menu di-cache di system prompt sekali + `get_menu` hanya mengembalikan
   ringkasan nama+harga; deskripsi diambil per item bila perlu.
2. Fuzzy match nama item + error message yang menyarankan nama terdekat,
   retry maks 1×.

Ukur sebelum/sesudah pada skenario pesanan yang sama (mis. 5 pesanan × 3
ulangan × 2 versi = 30 run): input/output token, jumlah tool call, latency,
estimasi cost. Angka hanya dari run nyata yang terkirim ke Sentry.

## Instrumentasi Sentry

- `sentry-sdk` Python 3.x, `traces_sample_rate=1.0`,
  `data_collection={"gen_ai": {...}}` untuk prompt/output (SDK 3.x:
  `send_default_pii` sudah dihapus).
- Span manual mengikuti konvensi gen_ai (aman untuk base_url custom,
  menghindari dobel span dari OpenAIIntegration otomatis):
  - root `invoke_agent Pasar Malam Stall-Keeper`, op `gen_ai.invoke_agent`
  - `chat <model>`, op `gen_ai.chat`, atribut
    `gen_ai.usage.input_tokens/output_tokens/total_tokens` dari `usage`
  - `execute_tool <tool>`, op `gen_ai.execute_tool`, argumen + hasil;
    tool gagal → status error + `error.type`
  - conversation id per sesi pesanan (bonus Conversations)
- DSN dibaca dari env `SENTRY_DSN`, tidak pernah di-hardcode/dicetak.

## Jadwal (setengah hari total, tidak mengganggu Stellar/IRIS)

- 18–19 Des: tidak dikerjakan (OpenGame tutup 19 Des 14:59).
- 20 Des: Chroma submit dulu; Sentry hanya setup akun (parent browser, ±15 mnt).
- 21 Des malam (±1,5 jam): scaffold agent v1 + instrumentasi, smoke test
  1 trace masuk dashboard.
- 22 Des (±2 jam): run skenario v1, terapkan fix v2, run ulang, kumpulkan
  angka + screenshot dashboard (parent browser untuk screenshot).
- 23 Des (±1 jam): tulis postingan Inggris dari template resmi, publish DEV
  `#sentrychallenge`, repo GitHub publik sebagai demo link.
- 24–29 Des: kosong untuk Stellar (deadline 30 Des) + IRIS. Buffer Sentry
  sampai 28 Des 14:59 bila ada yang molor.

## Kebutuhan akun (parent browser / Yusron)

1. **Sentry**: daftar di sentry.io pakai Google draconite2@gmail.com,
   plan **Developer (gratis, tanpa kartu)** — Agent Tracing termasuk di free
   plan menurut FAQ challenge. Buat org + project Python.
   STOP kalau diminta kartu/fee.
2. **DSN project**: simpan hanya lewat Secure Vault (custom connector /
   env injection), jangan pernah ditampilkan di chat/log/repo.
3. **DEV**: akun @draconite2 sudah login (dipakai artikel CoinGecko) —
   tidak perlu akun baru.
4. Screenshot dashboard Sentry (Agents/Conversations/traces) butuh sesi
   browser parent yang login Sentry pada 22 Des.

## Risiko / catatan jujur

- Hanya 3 pemenang, challenge DEV biasanya ramai; ini entri ringan,
  bukan prioritas di atas Stellar/IRIS.
- Tool-calling 100milionseek belum teruji; fallback JSON-action disiapkan.
- Jangan pakai kredit smol machines / API berbayar apa pun untuk ini.
- Payout winner-stage (affidavit + form pajak/W-8BEN), bukan KYC-to-enter.
