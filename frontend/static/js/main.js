document.addEventListener("DOMContentLoaded", function () {
    // Prevent accidental double submissions without blocking native form POST
    document.querySelectorAll("form").forEach(function (form) {
        form.addEventListener("submit", function () {
            const submitBtn = form.querySelector('button[type="submit"]');
            if (submitBtn) {
                setTimeout(function () {
                    submitBtn.disabled = true;
                }, 0);
            }
        });
    });

    // Confirmation prompt for delete buttons
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
        form.addEventListener("submit", function (e) {
            const msg = form.getAttribute("data-confirm") || "Are you sure?";
            if (!window.confirm(msg)) {
                e.preventDefault();
                const submitBtn = form.querySelector('button[type="submit"]');
                if (submitBtn) {
                    submitBtn.disabled = false;
                }
            }
        });
    });
});
