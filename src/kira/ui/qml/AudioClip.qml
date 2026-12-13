import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The audio a voice model read aloud, played in the conversation: play or pause,
// where it is, and a copy saved where the user chooses. The receipt says what it cost.
Rectangle {
    id: clip
    property var audio: ({})
    signal saveRequested(var audio)
    readonly property string path: audio && audio.path ? String(audio.path) : ""
    readonly property bool current: path.length > 0 && audioPlayer.currentPath === path
    readonly property bool playing: current && audioPlayer.playing
    readonly property real duration: current && audioPlayer.duration > 0 ? audioPlayer.duration : Number(audio && audio.seconds || 0)
    readonly property real position: current ? audioPlayer.position : 0
    readonly property int smallFont: Math.max(10, appearance.uiFont.pixelSize - 1)
    visible: path.length > 0
    implicitHeight: visible ? layout.implicitHeight + 16 : 0
    radius: 10
    color: appearance.colors.surface
    border.color: appearance.colors.border

    KFormat { id: kformat }

    function clock(seconds) {
        const total = Math.max(0, Math.round(seconds))
        const minutes = Math.floor(total / 60), rest = total % 60
        return minutes + ":" + (rest < 10 ? "0" : "") + rest
    }
    function receipt() {
        const parts = [qsTr("Voce sintetica generata con AI")]
        if (audio.voice) parts.push(qsTr("voce %1").arg(audio.voice))
        if (audio.chars > 0) parts.push(qsTr("%1 caratteri").arg(Number(audio.chars).toLocaleString(kformat.uiLocale(), "f", 0)))
        // Counted by quota: the share of the month this audio used, never an amount.
        if (audio.quota_month_pct !== undefined && audio.free_lane !== true) parts.push(qsTr("%1 della quota").arg(kformat.share(audio.quota_month_pct)))
        else if (audio.free_lane === true) parts.push(audio.quota_month_pct !== undefined ? qsTr("corsia gratuita") : qsTr("0 € · corsia gratuita"))
        else if (audio.cost_eur !== undefined) parts.push(kformat.money(audio.cost_eur, "EUR", audio.cost_eur < 0.1 ? 3 : 2))
        return parts.join(" · ")
    }

    ColumnLayout {
        id: layout
        anchors.fill: parent; anchors.margins: 8
        spacing: 6
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            KButton {
                objectName: "audioPlay"
                iconName: clip.playing ? "pause" : "play"; primary: true
                implicitWidth: 36; implicitHeight: 36; cornerRadius: 18
                Accessible.name: clip.playing ? qsTr("Metti in pausa l'audio") : qsTr("Riproduci l'audio")
                toolTipText: clip.playing ? qsTr("Pausa") : clip.position > 0 ? qsTr("Riprendi") : qsTr("Riproduci")
                onClicked: audioPlayer.toggle(clip.audio)
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text {
                    objectName: "audioTitle"
                    Layout.fillWidth: true
                    text: String(clip.audio.model_name || clip.audio.model || qsTr("Audio"))
                    font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                    color: appearance.colors.text; textFormat: Text.PlainText; elide: Text.ElideRight
                }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: 4; radius: 2
                    color: appearance.colors.border
                    Rectangle {
                        objectName: "audioProgress"
                        width: clip.duration > 0 ? parent.width * Math.min(1, clip.position / clip.duration) : 0
                        height: parent.height; radius: 2
                        color: appearance.colors.accent
                    }
                }
            }
            Text {
                objectName: "audioTime"
                text: clip.clock(clip.position) + " / " + clip.clock(clip.duration)
                font.family: appearance.codeFont.family; font.pixelSize: clip.smallFont
                color: appearance.colors.muted; textFormat: Text.PlainText
            }
            KButton {
                objectName: "audioSave"
                text: qsTr("Salva con nome…"); subtle: true
                implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                onClicked: clip.saveRequested(clip.audio)
            }
            KButton {
                objectName: "audioFolder"
                visible: clip.audio.in_project === true
                text: qsTr("Apri cartella"); subtle: true
                implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                onClicked: audioPlayer.openFolder(clip.audio)
            }
        }
        Text {
            objectName: "audioReceipt"
            Layout.fillWidth: true
            text: clip.receipt()
            font.family: appearance.uiFont.family; font.pixelSize: clip.smallFont
            color: appearance.colors.muted; textFormat: Text.PlainText; wrapMode: Text.Wrap
        }
        Text {
            objectName: "audioLocation"
            Layout.fillWidth: true
            text: clip.audio.in_project === true ? qsTr("Salvato nel progetto: %1").arg("generated_audio/" + String(clip.audio.name || ""))
                                                 : qsTr("Conservato da Kira: il progetto è in sola lettura o la richiesta era in modalità piano. Usa «Salva con nome…» per tenerne una copia.")
            font.family: appearance.uiFont.family; font.pixelSize: clip.smallFont
            color: appearance.colors.muted; textFormat: Text.PlainText; wrapMode: Text.Wrap
        }
    }
}
