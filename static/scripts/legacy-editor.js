/* Keep the legacy toolbar and editing surface usable inside narrow patient frames. */
function initLegacyEditors() {
    nicEditors.allTextAreas();
    document.querySelectorAll('.nicEdit-panelContain').forEach(function (panel) {
        panel.parentElement.classList.add('legacy-editor-panel');
    });
    document.querySelectorAll('.nicEdit-main').forEach(function (editor) {
        editor.parentElement.classList.add('legacy-editor-body');
    });
}
