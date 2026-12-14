import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Quit Kira" while Kira is still working: a small window of its own, so it
// shows even when the main window is hidden next to the clock.
Window {
    id: quitWindow
    objectName: "quitConfirmation"
    title: qsTr("Esci da Kira")
    flags: Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
    modality: Qt.ApplicationModal
    transientParent: null
    width: 600
    height: Math.max(220, body.implicitHeight + 48)
    minimumWidth: 420
    color: appearance.colors.surfaceAlt
    visible: false
    // Closing this window is "Cancel".
    onClosing: desktop.cancelQuit()
    // The keyboard starts on «Annulla»: a key still held from Ctrl+Q, or pressed a moment
    // too late, never quits. The two ways to quit take the keyboard focus only after a
    // second; the mouse can choose them at once.
    property bool armed: false
    onVisibleChanged: {
        armed = false
        if (visible) {
            armTimer.restart()
            cancelButton.forceActiveFocus()
        } else {
            armTimer.stop()
        }
    }
    Timer { id: armTimer; interval: 1000; onTriggered: quitWindow.armed = true }

    function present() {
        show()
        raise()
        requestActivate()
    }

    Connections {
        target: desktop
        function onQuitConfirmationRequested() { quitWindow.present() }
        function onChanged() { if (desktop.quitState !== "confirm" && quitWindow.visible) quitWindow.hide() }
    }

    ColumnLayout {
        id: body
        anchors.fill: parent
        anchors.margins: 24
        spacing: 12
        Text {
            objectName: "quitTitle"
            text: qsTr("Kira sta ancora lavorando")
            font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize + 4; font.weight: Font.DemiBold
            color: appearance.colors.text
            Layout.fillWidth: true; wrapMode: Text.WordWrap
        }
        Repeater {
            model: desktop.quitLines
            Text {
                text: modelData
                textFormat: Text.PlainText
                font: appearance.uiFont
                color: appearance.colors.text
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
        }
        Text {
            objectName: "quitExplanation"
            text: qsTr("Se fermi adesso, la risposta si interrompe a metà. Le richieste in coda restano salvate: alla prossima apertura le ritrovi in pausa.")
            font: appearance.uiFont
            color: appearance.colors.muted
            Layout.fillWidth: true; wrapMode: Text.WordWrap
        }
        Text {
            text: qsTr("«Esci quando ha finito» mette in pausa la coda, aspetta la fine della risposta e poi chiude tutto.")
            font: appearance.uiFont
            color: appearance.colors.muted
            Layout.fillWidth: true; wrapMode: Text.WordWrap
        }
        Text {
            text: qsTr("Si chiudono anche Kira Local (anteprima), il browser di Kira e gli strumenti collegati.")
            font: appearance.uiFont
            color: appearance.colors.muted
            Layout.fillWidth: true; wrapMode: Text.WordWrap
        }
        Item { Layout.fillHeight: true; implicitHeight: 4 }
        Flow {
            objectName: "quitActions"
            Layout.fillWidth: true; spacing: 8; layoutDirection: Qt.RightToLeft
            KButton { id: whenDoneButton; objectName: "quitWhenDone"; text: qsTr("Esci quando ha finito"); primary: true
                      focusPolicy: quitWindow.armed ? Qt.StrongFocus : Qt.NoFocus
                      onClicked: desktop.confirmQuit("when_done") }
            KButton { objectName: "quitStop"; text: qsTr("Ferma ed esci")
                      focusPolicy: quitWindow.armed ? Qt.StrongFocus : Qt.NoFocus
                      onClicked: desktop.confirmQuit("stop") }
            KButton { id: cancelButton; objectName: "quitCancel"; text: qsTr("Annulla"); onClicked: { quitWindow.hide(); desktop.cancelQuit() } }
        }
    }
    Shortcut { sequence: "Esc"; onActivated: { quitWindow.hide(); desktop.cancelQuit() } }
    // Enter and Return choose the button with the focus: «Annulla» until the others are armed.
    Shortcut { sequence: "Return"; onActivated: quitWindow.activateFocused() }
    Shortcut { sequence: "Enter"; onActivated: quitWindow.activateFocused() }
    function activateFocused() {
        var item = quitWindow.activeFocusItem
        if (item === whenDoneButton && armed) desktop.confirmQuit("when_done")
        else if (item && item.objectName === "quitStop" && armed) desktop.confirmQuit("stop")
        else { quitWindow.hide(); desktop.cancelQuit() }
    }
}
