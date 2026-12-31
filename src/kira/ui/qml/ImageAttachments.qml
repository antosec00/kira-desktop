import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    property var images: []
    property bool editable: false
    // Pictures a model produced: shown large, with a way to open the saved file.
    property bool generated: false
    // The user's photos (in the composer, or in a message sent) open in the picture editor too.
    property bool editPhotos: false
    readonly property int previewHeight: 190
    // An edit whose answer changed more than the selected zone says so under its picture.
    readonly property bool framingNotes: generated && images.some(function(image) {
        return image && image.edit && image.edit.outcome === "model_image" })
    readonly property bool editorAvailable: typeof imageEditor !== "undefined" && imageEditor !== null
    // ✎ Modifica: the same button on a picture Kira Cloud made and on a photo of the user.
    component EditButton: KButton {
        id: editButton
        required property var picture
        // A photo of the user rather than a picture Kira Cloud made.
        property bool photo: false
        text: qsTr("Modifica"); iconName: "pen"; iconSize: 14; primary: true
        // The pen close to its word: the label starts after the icon.
        leftAligned: true
        // The word, the pen's 39 px and 10 px after it, plus the style's own padding.
        implicitWidth: Math.ceil(editWord.advanceWidth) + 53 + leftPadding + rightPadding
        implicitHeight: 24 + Math.max(0, appearance.uiFont.pixelSize - 13)
        TextMetrics { id: editWord; font: editButton.font; text: editButton.text }
        onClicked: photo ? imageEditor.openPhoto(picture) : imageEditor.openImage(picture)
        Accessible.name: qsTr("Modifica l'immagine %1").arg(picture.name)
    }
    implicitHeight: images.length ? (generated ? previewHeight + 92 + Math.max(0, appearance.uiFont.pixelSize - 13) * 3
                                                 + (framingNotes ? 18 + Math.max(0, appearance.uiFont.pixelSize - 13) : 0) : 92) : 0
    visible: images.length > 0
    Flickable {
        anchors.fill: parent
        clip: true
        contentWidth: imageRow.implicitWidth
        contentHeight: height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.horizontal: KScrollBar {}
        Row {
            id: imageRow
            spacing: 8
            Repeater {
                model: root.images
                delegate: Rectangle {
                    id: imageCard
                    required property var modelData
                    readonly property real ratio: modelData.width > 0 && modelData.height > 0 ? modelData.width / modelData.height : 1
                    readonly property int previewWidth: Math.max(150, Math.min(420, Math.round(root.previewHeight * ratio)))
                    readonly property bool photoEditable: !root.generated && root.editPhotos && root.editorAvailable
                        && imageEditor.chatEditable && imageEditor.canEdit(modelData)
                    // A photo Kira reduced to fit the limits: its card names the original's size too.
                    readonly property bool reduced: !root.generated && modelData.original_width > 0
                        && modelData.original_height > 0
                    width: root.generated ? previewWidth + 12
                        : Math.max(190, 82 + Math.max(photoActions.implicitWidth, reduced ? Math.ceil(sizeLine.implicitWidth) : 0))
                    height: root.generated ? root.implicitHeight - 10 : 82
                    radius: 8
                    color: appearance.colors.surface
                    border.color: appearance.colors.border
                    GridLayout {
                        anchors.fill: parent; anchors.margins: 6
                        columns: root.generated ? 1 : 2; columnSpacing: 6; rowSpacing: 4
                        Image {
                            objectName: "imageThumbnail_" + imageCard.modelData.id
                            source: workspace.imagePreview(imageCard.modelData)
                            asynchronous: true
                            sourceSize.width: root.generated ? 840 : 128; sourceSize.height: root.generated ? 840 : 128
                            Layout.preferredWidth: root.generated ? imageCard.previewWidth : 58
                            Layout.preferredHeight: root.generated ? root.previewHeight : 58
                            fillMode: Image.PreserveAspectFit
                            Accessible.name: qsTr("Anteprima dell'immagine %1").arg(imageCard.modelData.name)
                            TapHandler { enabled: root.generated; onTapped: workspace.openGeneratedImage(imageCard.modelData) }
                            HoverHandler { enabled: root.generated; cursorShape: Qt.PointingHandCursor }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 3
                            Text {
                                text: imageCard.modelData.name
                                Layout.fillWidth: true; elide: Text.ElideMiddle
                                color: appearance.colors.text; font: appearance.uiFont; textFormat: Text.PlainText
                            }
                            Text {
                                id: sizeLine
                                objectName: "imageSize_" + imageCard.modelData.id
                                text: imageCard.reduced
                                    ? qsTr("%1 × %2 · ridotta da %3 × %4").arg(imageCard.modelData.width).arg(imageCard.modelData.height)
                                        .arg(imageCard.modelData.original_width).arg(imageCard.modelData.original_height)
                                    : imageCard.modelData.width + " × " + imageCard.modelData.height
                                Layout.fillWidth: true; elide: Text.ElideRight
                                color: appearance.colors.muted; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                font.family: appearance.uiFont.family; textFormat: Text.PlainText
                                readonly property string why: qsTr("Kira ha ridotto la foto quanto serviva per allegarla. Il file sul tuo computer non cambia.")
                                Accessible.name: text
                                Accessible.description: imageCard.reduced ? why : ""
                                HoverHandler { id: sizeHover; enabled: imageCard.reduced }
                                KToolTip { visible: imageCard.reduced && sizeHover.hovered; text: sizeLine.why }
                            }
                            RowLayout {
                                id: photoActions
                                visible: !root.generated && (root.editable || imageCard.photoEditable)
                                spacing: 6
                                EditButton {
                                    objectName: "editPhoto_" + imageCard.modelData.id
                                    // A photo of a Kira Cloud chat, while Kira holds its private copy.
                                    visible: imageCard.photoEditable
                                    picture: imageCard.modelData
                                    photo: true
                                }
                                KButton {
                                    objectName: "removeImage_" + imageCard.modelData.id
                                    visible: root.editable
                                    text: qsTr("Rimuovi"); subtle: true
                                    implicitHeight: 24 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                    onClicked: workspace.removeDraftImage(imageCard.modelData.id)
                                    Accessible.name: qsTr("Rimuovi l'immagine %1").arg(imageCard.modelData.name)
                                }
                            }
                            Text {
                                objectName: "imageFraming_" + imageCard.modelData.id
                                visible: root.generated && !!imageCard.modelData.edit && imageCard.modelData.edit.outcome === "model_image"
                                text: qsTr("Il modello ha cambiato anche il resto: ho tenuto la sua immagine")
                                Layout.fillWidth: true; elide: Text.ElideRight
                                color: appearance.colors.warning; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                font.family: appearance.uiFont.family; textFormat: Text.PlainText
                            }
                            RowLayout {
                                visible: root.generated
                                spacing: 6
                                EditButton {
                                    objectName: "editImage_" + imageCard.modelData.id
                                    // A picture Kira Cloud made, while Kira still holds its private copy.
                                    visible: root.editorAvailable && imageEditor.chatEditable && imageEditor.canEdit(imageCard.modelData)
                                    picture: imageCard.modelData
                                }
                                KButton {
                                    objectName: "openImage_" + imageCard.modelData.id
                                    text: qsTr("Apri"); subtle: true
                                    implicitHeight: 24 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                    onClicked: workspace.openGeneratedImage(imageCard.modelData)
                                    Accessible.name: qsTr("Apri l'immagine %1").arg(imageCard.modelData.name)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
