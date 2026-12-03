const nextVisit = document.getElementById('next_visit');
document.querySelectorAll('[data-visit-date]').forEach((button) => {
    button.addEventListener('click', () => {
        nextVisit.value = button.dataset.visitDate;
    });
});

if (typeof initLegacyEditors === 'function' && typeof nicEditor === 'function') {
    const textareas = document.querySelectorAll('[data-summary-rich]');
    textareas.forEach((textarea) => {
        textarea.value = textarea.dataset.summaryRich;
    });
    initLegacyEditors('[data-summary-rich]');
    textareas.forEach((textarea) => {
        const surface = textarea.previousElementSibling.querySelector('.nicEdit-main');
        textarea.removeAttribute('maxlength');
        surface.style.height = surface.style.minHeight;
        surface.style.minHeight = '3em';
        surface.setAttribute('role', 'textbox');
        surface.setAttribute('aria-multiline', 'true');
        surface.setAttribute('aria-labelledby', textarea.id + '-label');
        const format = document.createElement('input');
        format.type = 'hidden';
        format.name = 'summary_rich';
        format.value = textarea.name;
        textarea.after(format);
    });
}
