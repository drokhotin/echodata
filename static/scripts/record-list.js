/* Refresh the server-sorted list after saving, including changed record times. */
function updateRecordList(recordId, refresh) {
    const frame = parent.document.getElementById('leftframe');
    if (!frame || !recordId) return;
    function selectRecord() {
        const doc = frame.contentDocument;
        if (!doc) return;
        doc.querySelectorAll('.recordrow').forEach(function (row) {
            row.classList.toggle('w3-teal', row.id === 'rline' + recordId);
        });
    }
    if (refresh) {
        const previous = frame.contentWindow;
        const included = Array.isArray(previous.sortsin) ? previous.sortsin.slice() : null;
        const excluded = Array.isArray(previous.sortsout) ? previous.sortsout.slice() : null;
        const allIncluded = included && Array.isArray(previous.sortsall) &&
            previous.sortsall.every(function (sort) { return included.includes(sort); });
        frame.addEventListener('load', function () {
            const current = frame.contentWindow;
            if (included && excluded && typeof current.filterTable === 'function') {
                current.sortsin = allIncluded ? [''] : included;
                current.sortsout = excluded;
                current.filterTable();
            }
            selectRecord();
        }, {once: true});
        frame.contentWindow.location.reload();
    } else {
        selectRecord();
    }
}
