import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A turn's work in one block: what Kira did in a line ("Ha lavorato 4 min · 12 comandi ·
// 3 file letti"), the operation in progress, failures counted, Kira's latest sentence,
// and every step on click.
KButton {
    id: group
    property int operationCount: 0
    property bool expanded: false
    property bool needsAttention: false
    property string outcome: "unknown"
    property bool motionEnabled: false
    // The owner's summary of the operations by kind; empty falls back to the count.
    property string summaryText: ""
    // Failures and unconfirmed outcomes ("1 errore"), written in the danger colour.
    property string issueText: ""
    // The operation in progress, already phrased ("Sta eseguendo: …"); shown while it runs.
    property string currentText: ""
    // Kira's latest sentence inside the block, while it is closed.
    property string noteText: ""
    readonly property string outcomeLabel: outcome === "running" ? qsTr("in corso")
        : outcome === "waiting" ? qsTr("in attesa del browser")
        : outcome === "completed" ? qsTr("completato")
        : outcome === "error" ? qsTr("errore")
        : outcome === "unconfirmed" ? qsTr("esito non confermato")
        : outcome === "paused" ? qsTr("in pausa")
        : outcome === "queued" ? qsTr("in coda")
        : outcome === "cancelled" ? qsTr("annullato") : ""
    readonly property string summary: summaryText.length > 0 ? summaryText
        : operationCount === 1 ? qsTr("Attività di Kira · 1 operazione")
        : qsTr("Attività di Kira · %1 operazioni").arg(operationCount)
    // A completed receipt shows its tick; any other outcome is also written, unless the
    // failures are already counted.
    readonly property bool outcomeWritten: outcomeLabel.length > 0 && outcome !== "completed"
        && !(issueText.length > 0 && (outcome === "error" || outcome === "unconfirmed"))
    text: summary + (outcomeWritten ? " · " + outcomeLabel : "")
    leftAligned: true
    subtle: true
    destructive: needsAttention
    implicitWidth: 320
    implicitHeight: Math.max(34, groupContent.implicitHeight + 14)
    leftPadding: 10; rightPadding: 10; topPadding: 7; bottomPadding: 7
    toolTipText: expanded ? qsTr("Richiudi le operazioni; i risultati originali restano disponibili.")
        : issueText.length > 0 ? qsTr("Apri le operazioni al primo passo non riuscito.")
        : qsTr("Apri le operazioni e consulta risultati, dati e comandi originali.")
    Accessible.name: [summary, issueText, outcomeLabel, currentText, noteText].filter(function(part) { return part.length > 0 }).join(" · ")
    Accessible.description: toolTipText
    contentItem: RowLayout {
        id: groupContent
        spacing: 8
        StatusIndicator {
            id: groupStatus
            objectName: "toolGroupStatus"
            state: group.outcome
            animate: group.motionEnabled
            Layout.preferredWidth: 14; Layout.preferredHeight: 14; diameter: 14
            Layout.alignment: Qt.AlignTop; Layout.topMargin: 2
            Accessible.ignored: true
        }
        ColumnLayout {
            spacing: 3
            Layout.fillWidth: true; Layout.minimumWidth: 0
            Text {
                objectName: "toolGroupSummary"
                // The failures follow the summary in their own colour.
                text: group.issueText.length > 0
                    ? group.text.replace(/&/g, "&amp;").replace(/</g, "&lt;") + " · <font color=\"" + appearance.colors.danger + "\">"
                      + group.issueText.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</font>"
                    : group.text
                textFormat: group.issueText.length > 0 ? Text.StyledText : Text.PlainText
                font.family: appearance.uiFont.family
                font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                color: ["error", "unconfirmed", "waiting"].indexOf(group.outcome) >= 0 && group.issueText.length === 0
                    ? groupStatus.statusColor : appearance.colors.textSecondary
                Layout.fillWidth: true; Layout.minimumWidth: 0
                wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
            }
            Text {
                objectName: "toolGroupCurrent"
                visible: text.length > 0
                text: group.currentText; textFormat: Text.PlainText
                font.family: appearance.codeFont.family
                font.styleName: appearance.codeFont.styleName
                font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                color: appearance.colors.text
                Layout.fillWidth: true; Layout.minimumWidth: 0
                maximumLineCount: 1; elide: Text.ElideRight
            }
            Text {
                objectName: "toolGroupNote"
                visible: text.length > 0
                text: group.noteText; textFormat: Text.PlainText
                font.family: appearance.contentFont.family
                font.italic: true
                font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                color: appearance.colors.muted
                Layout.fillWidth: true; Layout.minimumWidth: 0
                wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
            }
        }
        Text {
            objectName: "toolGroupDetailsHint"
            text: group.expanded ? qsTr("Nascondi") : qsTr("Dettagli")
            textFormat: Text.PlainText
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
            color: appearance.colors.muted
            Layout.alignment: Qt.AlignTop; Layout.topMargin: 1
            Accessible.ignored: true
        }
        KIcon {
            name: group.expanded ? "chevron-down" : "chevron-right"
            ink: appearance.colors.muted
            Layout.preferredWidth: 12; Layout.preferredHeight: 12
            Layout.alignment: Qt.AlignTop; Layout.topMargin: 3
            Accessible.ignored: true
        }
    }
    background: Rectangle {
        radius: 9
        color: group.down ? appearance.colors.pressed : group.hovered ? appearance.colors.hover : appearance.colors.surface
        border.width: group.visualFocus ? 2 : 1
        border.color: group.visualFocus ? appearance.colors.accent
            : group.needsAttention ? groupStatus.statusColor : appearance.colors.border
    }
}
