import QtQuick

// Shared presentation rules for views that show provider identifiers or
// service timestamps. Unknown values stay literal; nothing here changes state.
QtObject {
    // The same names the provider selectors show.
    function providerLabel(backend) {
        switch (String(backend || "")) {
        case "ollama": return "Ollama"
        case "codex": return "Codex"
        case "openai_chatgpt": return qsTr("OpenAI diretto · ChatGPT")
        case "deepseek_account": return qsTr("DeepSeek Account")
        case "deepseek_web": return qsTr("DeepSeek Web · sperimentale")
        case "claude_code": return qsTr("Claude Code · uso personale")
        case "google_cloud": return qsTr("Google Cloud · Vertex AI")
        case "openrouter": return qsTr("OpenRouter")
        case "kira_cloud": return qsTr("Kira Cloud")
        case "openai_compatible": return qsTr("Endpoint compatibile OpenAI")
        case "claude_api": return "Claude API"
        case "kira_local": return qsTr("Kira Local (anteprima)")
        }
        return String(backend || "")
    }

    // Kira's operations by kind (read, write, search, command, web, other), as the
    // compact receipts and the work panel name them: "Ha letto 2 file · eseguito 1 comando".
    readonly property var workKinds: ["read", "write", "search", "command", "web", "other"]
    function workKindIcon(kind) {
        switch (String(kind || "")) {
        case "read": return "file"
        case "write": return "pen"
        case "search": return "search"
        case "command": return "code"
        case "web": return "browser"
        }
        return "activity"
    }
    function workPhrase(kind, count, alone) {
        const n = Number(count) || 0
        switch (String(kind || "")) {
        case "read": return n === 1 ? qsTr("letto 1 file") : qsTr("letto %1 file").arg(n)
        case "write": return n === 1 ? qsTr("modificato 1 file") : qsTr("modificato %1 file").arg(n)
        case "search": return n === 1 ? qsTr("cercato nei file 1 volta") : qsTr("cercato nei file %1 volte").arg(n)
        case "command": return n === 1 ? qsTr("eseguito 1 comando") : qsTr("eseguito %1 comandi").arg(n)
        case "web": return n === 1 ? qsTr("usato il web 1 volta") : qsTr("usato il web %1 volte").arg(n)
        }
        if (alone) return n === 1 ? qsTr("svolto 1 operazione") : qsTr("svolto %1 operazioni").arg(n)
        return n === 1 ? qsTr("svolto 1 altra operazione") : qsTr("svolto %1 altre operazioni").arg(n)
    }
    function workSummary(kinds) {
        const counts = kinds || ({})
        const present = workKinds.filter(function(kind) { return Number(counts[kind]) > 0 })
        if (!present.length) return ""
        const parts = present.map(function(kind) { return workPhrase(kind, counts[kind], present.length === 1) })
        const text = qsTr("Ha %1").arg(parts.join(" · "))
        return text.charAt(0).toUpperCase() + text.slice(1)
    }

    // Ollama has its own thinking choice; DeepSeek Web and the OpenAI-compatible
    // endpoint declare no reasoning levels: every view hides the reasoning level for them.
    function offersEffort(backend) {
        return ["ollama", "deepseek_web", "openai_compatible", "kira_local"].indexOf(String(backend || "")) < 0
    }

    // Model lists. Kinds, orders and the special groups are named here; a maker keeps the
    // name the catalog gives it.
    function modelKindLabel(kind) {
        switch (String(kind || "")) {
        case "text": return qsTr("Testo")
        case "image": return qsTr("Immagini")
        case "audio": return qsTr("Audio")
        }
        return qsTr("Tutti")
    }
    function modelSortLabel(sort) {
        switch (String(sort || "")) {
        case "price_low": return qsTr("Più economici")
        case "price_high": return qsTr("Più costosi")
        case "capability": return qsTr("Più capaci")
        }
        return qsTr("Consigliati")
    }
    function modelGroupLabel(group) {
        switch (String(group || "")) {
        case "__quick__": return qsTr("Scelte rapide")
        case "__text__": return qsTr("Modelli di testo")
        case "__image__": return qsTr("Modelli per immagini")
        case "__audio__": return qsTr("Modelli vocali")
        }
        return String(group || "")
    }
    // Numbers follow the interface language, like the amounts the account panel shows.
    function uiLocale() {
        return Qt.locale(typeof localization !== "undefined" ? localization.language : "")
    }
    function money(value, currency, digits) {
        return Number(value).toLocaleString(uiLocale(), "f", digits) + " " + (currency === "USD" ? "$" : "€")
    }
    // The price as the catalog states it: per image for pictures, read / written per 1M tokens for text.
    function modelPrice(row) {
        const pricing = row && row.pricing ? row.pricing : null
        if (!pricing) return ""
        if (pricing.per_image > 0) return qsTr("da %1 a immagine").arg(money(pricing.per_image, pricing.currency, pricing.per_image < 0.1 ? 3 : 2))
        if (row.capabilities && row.capabilities.audio_generation === true) return voicePrice(pricing)
        if (!(pricing.input_per_1m > 0) && !(pricing.output_per_1m > 0)) return ""
        return qsTr("%1 / %2 per 1M").arg(Number(pricing.input_per_1m).toLocaleString(uiLocale(), "f", 2)).arg(money(pricing.output_per_1m, pricing.currency, 2))
    }
    // A voice is priced per second of audio (an upper bound) or per minute of speech.
    function voicePrice(pricing) {
        if (pricing.per_second > 0) return qsTr("%1 al minuto").arg(money(pricing.per_second * 60, pricing.currency, 2))
        if (pricing.per_minute > 0) return qsTr("circa %1 al minuto").arg(money(pricing.per_minute, pricing.currency, pricing.per_minute < 0.01 ? 4 : 3))
        if (pricing.per_kchar > 0) return qsTr("%1 per 1.000 caratteri").arg(money(pricing.per_kchar, pricing.currency, 3))
        return ""
    }
    function modelScore(row) {
        const scores = row && row.scores ? row.scores : null
        const value = scores ? Number(row.kind === "image" ? scores.image : scores.intelligence) : 0
        return value > 0 ? value : 0
    }
    // One line beside a model's name in a list: who makes it, how capable, what it costs.
    function modelDetail(row) {
        if (!row) return ""
        const parts = []
        const group = modelGroupLabel(row.group)
        if (group.length > 0) parts.push(group)
        const score = modelScore(row)
        if (score > 0) parts.push(qsTr("indice %1").arg(Number(score).toLocaleString(uiLocale(), "f", 0)))
        const price = modelPrice(row)
        if (price.length > 0) parts.push(price)
        return parts.join("  ·  ")
    }

    // A message row records an internal state word (or a service state); its
    // header shows the label the app already uses for that state, never the
    // word itself. Labels the service wrote (guidance, team) are already readable.
    function messageStatus(status) {
        const text = String(status || "")
        switch (text.toLowerCase()) {
        case "": return ""
        case "streaming": return qsTr("Sto rispondendo…")
        case "in esecuzione": case "running": case "started": return qsTr("in esecuzione")
        case "completo": case "completed": case "complete": case "success": case "succeeded": return qsTr("completo")
        case "confermato": case "confirmed": return qsTr("confermato")
        case "errore": case "error": case "failed": case "failure": return qsTr("errore")
        case "incompleto": case "incomplete": case "interrupted": return qsTr("incompleto")
        case "esito non confermato": case "unconfirmed": return qsTr("esito non confermato")
        case "in attesa del browser": return qsTr("in attesa del browser")
        case "in attesa": case "waiting": return qsTr("In attesa")
        case "awaiting_input": return qsTr("Serve una decisione")
        case "in coda": case "queued": case "pending": return qsTr("In coda")
        case "in pausa": case "paused": return qsTr("In pausa")
        case "annullato": case "cancelled": case "canceled": return qsTr("Annullato")
        case "cancelling": return qsTr("Arresto richiesto")
        case "unknown": return qsTr("Esito sconosciuto")
        }
        // Any other bare machine word stays hidden behind the unknown outcome.
        return /^[a-z_]+$/.test(text) ? qsTr("Esito sconosciuto") : qsTr(text)
    }

    // Service timestamps are ISO 8601 in UTC; show them in the interface
    // language and the computer's time zone, like the Python views do.
    function timestamp(value) {
        const text = String(value || "")
        const moment = new Date(text)
        if (!text.length || isNaN(moment.getTime())) return text
        const language = typeof localization !== "undefined" ? localization.language : ""
        return moment.toLocaleString(Qt.locale(language), "d MMM yyyy, HH:mm")
    }

    // How long ago, in one short label beside a chat or a project: "5 min", "3 h",
    // "4 g", "1 mese", "2 anni" (in English "4 d", "1 mo", "2 y").
    function relativeTime(value) {
        const text = String(value || "")
        const moment = new Date(text)
        if (!text.length || isNaN(moment.getTime())) return ""
        const minutes = Math.max(1, Math.floor((Date.now() - moment.getTime()) / 60000))
        if (minutes < 60) return qsTr("%1 min").arg(minutes)
        const hours = Math.floor(minutes / 60)
        if (hours < 24) return qsTr("%1 h").arg(hours)
        const days = Math.floor(hours / 24)
        if (days < 30) return qsTr("%1 g").arg(days)
        const months = Math.floor(days / 30)
        if (months < 12) return months === 1 ? qsTr("%1 mese").arg(months) : qsTr("%1 mesi").arg(months)
        const years = Math.max(1, Math.floor(days / 365))
        return years === 1 ? qsTr("%1 anno").arg(years) : qsTr("%1 anni").arg(years)
    }
}
