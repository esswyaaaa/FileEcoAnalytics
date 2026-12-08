/* ==========================================================
   FILEECO ANALYTICS
   Lifecycle Management Interface
   ========================================================== */

(function () {
    "use strict";


    /* ======================================================
       01. CONFIGURATION
       ====================================================== */

    const CONFIG = Object.freeze({

        toastDuration: {
            success: 4000,
            info: 5000,
            warning: 7000,
            error: 12000
        },

        toastLimit: 4,

        copyFeedbackDuration: 1800,

        searchDelay: 120,

        animationDuration: 180,

        deleteConfirmationWord: "УДАЛИТЬ"

    });


    /* ======================================================
       02. APPLICATION STATE
       ====================================================== */

    let root = null;

    let toastContainer = null;

    let confirmationDialog = null;

    let confirmationResolver = null;

    let confirmationTrigger = null;

    let confirmationPending = false;

    const submittingForms = new WeakSet();

    const pendingConfirmationForms = new WeakSet();

    const confirmedForms = new WeakSet();

    const formSnapshots = new WeakMap();

    const copyTimers = new WeakMap();


    /* ======================================================
       03. DOM UTILITIES
       ====================================================== */

    function query(selector, container = root) {

        if (!container) {
            return null;
        }

        return container.querySelector(selector);

    }


    function queryAll(selector, container = root) {

        if (!container) {
            return [];
        }

        return Array.from(
            container.querySelectorAll(selector)
        );

    }


    function createElement(tag, className = "", text = "") {

        const element = document.createElement(tag);

        if (className) {
            element.className = className;
        }

        if (text) {
            element.textContent = text;
        }

        return element;

    }


    function normalizeText(value) {

        return String(value ?? "")
            .normalize("NFKC")
            .toLocaleLowerCase("ru-RU")
            .replace(/\s+/g, " ")
            .trim();

    }


    function debounce(callback, delay) {

        let timer = null;

        return function (...args) {

            window.clearTimeout(timer);

            timer = window.setTimeout(
                () => callback.apply(this, args),
                delay
            );

        };

    }


    function isElement(value) {

        return value instanceof Element;

    }


    function getElementById(id) {

        if (!id) {
            return null;
        }

        const element = document.getElementById(id);

        if (!element || !root.contains(element)) {
            return null;
        }

        return element;

    }


    /* ======================================================
       04. TOAST NOTIFICATIONS
       ====================================================== */

    function getToastContainer() {

        if (toastContainer && toastContainer.isConnected) {
            return toastContainer;
        }

        toastContainer = createElement(
            "div",
            "lifecycle-toast-container"
        );

        toastContainer.setAttribute(
            "aria-label",
            "Уведомления модуля жизненного цикла"
        );

        root.appendChild(toastContainer);

        return toastContainer;

    }


    function removeToast(toast) {

        if (!toast || !toast.isConnected) {
            return;
        }

        if (toast.dataset.removing === "true") {
            return;
        }

        toast.dataset.removing = "true";

        toast.classList.add("is-leaving");

        window.setTimeout(() => {

            toast.remove();

        }, CONFIG.animationDuration);

    }


    function showToast(message, type = "info") {

        const allowedTypes = [
            "success",
            "info",
            "warning",
            "error"
        ];

        const safeType = allowedTypes.includes(type)
            ? type
            : "info";

        const container = getToastContainer();

        const currentToasts = Array.from(
            container.children
        );

        if (currentToasts.length >= CONFIG.toastLimit) {

            currentToasts
                .slice(
                    0,
                    currentToasts.length
                    - CONFIG.toastLimit
                    + 1
                )
                .forEach((item) => item.remove());

        }

        const toast = createElement(
            "div",
            `lifecycle-toast lifecycle-toast-${safeType}`
        );

        toast.setAttribute(
            "role",
            safeType === "error" ? "alert" : "status"
        );

        const content = createElement(
            "div",
            "lifecycle-toast-message",
            String(message)
        );

        const closeButton = createElement(
            "button",
            "lifecycle-toast-close",
            "×"
        );

        closeButton.type = "button";

        closeButton.setAttribute(
            "aria-label",
            "Закрыть уведомление"
        );

        toast.append(content, closeButton);

        container.appendChild(toast);

        let timer = null;

        function startTimer() {

            window.clearTimeout(timer);

            timer = window.setTimeout(

                () => removeToast(toast),

                CONFIG.toastDuration[safeType]

            );

        }

        function stopTimer() {

            window.clearTimeout(timer);

        }

        closeButton.addEventListener("click", () => {

            stopTimer();

            removeToast(toast);

        });

        toast.addEventListener(
            "mouseenter",
            stopTimer
        );

        toast.addEventListener(
            "mouseleave",
            startTimer
        );

        toast.addEventListener(
            "focusin",
            stopTimer
        );

        toast.addEventListener("focusout", (event) => {

            if (!toast.contains(event.relatedTarget)) {
                startTimer();
            }

        });

        startTimer();

    }


    /* ======================================================
       05. CLIPBOARD
       ====================================================== */

    function legacyCopy(text) {

        const activeElement = document.activeElement;

        const selection = window.getSelection();

        const savedRanges = [];

        if (selection) {

            for (
                let index = 0;
                index < selection.rangeCount;
                index += 1
            ) {

                savedRanges.push(
                    selection.getRangeAt(index).cloneRange()
                );

            }

        }

        const textarea = document.createElement(
            "textarea"
        );

        textarea.value = text;

        textarea.readOnly = true;

        textarea.style.position = "fixed";
        textarea.style.top = "0";
        textarea.style.left = "-9999px";
        textarea.style.opacity = "0";

        document.body.appendChild(textarea);

        let copied = false;

        try {

            textarea.focus();

            textarea.select();

            textarea.setSelectionRange(
                0,
                textarea.value.length
            );

            if (
                typeof document.execCommand
                === "function"
            ) {

                copied = document.execCommand("copy");

            }

        } catch (error) {

            copied = false;

        } finally {

            textarea.remove();

            if (
                activeElement
                && typeof activeElement.focus === "function"
            ) {

                activeElement.focus({
                    preventScroll: true
                });

            }

            if (selection) {

                selection.removeAllRanges();

                savedRanges.forEach((range) => {

                    try {

                        selection.addRange(range);

                    } catch (error) {

                        // The original selection may no longer exist.

                    }

                });

            }

        }

        return copied;

    }


    async function copyText(value) {

        const text = String(value ?? "");

        if (!text.trim()) {
            return false;
        }

        if (
            navigator.clipboard
            && window.isSecureContext
        ) {

            try {

                await navigator.clipboard.writeText(text);

                return true;

            } catch (error) {

                // Use the fallback for unsupported browsers.

            }

        }

        return legacyCopy(text);

    }


    function showCopyFeedback(button) {

        const previousTimer = copyTimers.get(button);

        if (previousTimer) {

            window.clearTimeout(previousTimer);

        }

        button.classList.add("is-copy-success");

        const timer = window.setTimeout(() => {

            button.classList.remove("is-copy-success");

            copyTimers.delete(button);

        }, CONFIG.copyFeedbackDuration);

        copyTimers.set(button, timer);

    }


    async function handleCopy(button) {

        let text = button.getAttribute("data-copy-text");

        if (text === null) {

            const targetId = button.getAttribute(
                "data-copy-target"
            );

            const target = getElementById(targetId);

            if (target) {

                text = target.textContent;

            }

        }

        if (text === null || !text.trim()) {

            showToast(
                "Нет данных для копирования.",
                "warning"
            );

            return;

        }

        try {

            const copied = await copyText(text);

            if (!copied) {

                showToast(
                    "Не удалось скопировать данные. "
                    + "Выделите и скопируйте их вручную.",
                    "error"
                );

                return;

            }

            showCopyFeedback(button);

            showToast(
                "Данные скопированы в буфер обмена.",
                "success"
            );

        } catch (error) {

            showToast(
                "Не удалось выполнить копирование.",
                "error"
            );

        }

    }


    /* ======================================================
       06. EXPANDABLE DETAILS
       ====================================================== */

    function updateDisclosure(target, expanded) {

        if (!target || !target.id) {
            return;
        }

        target.hidden = !expanded;

        const controls = queryAll("[aria-controls]");

        controls.forEach((control) => {

            const controlledIds = (
                control.getAttribute("aria-controls") || ""
            ).split(/\s+/);

            if (controlledIds.includes(target.id)) {

                control.setAttribute(
                    "aria-expanded",
                    String(expanded)
                );

            }

        });

    }


    function toggleDetails(button, prefix, attribute) {

        const explicitTarget = button.getAttribute(
            "aria-controls"
        );

        const identifier = button.getAttribute(attribute);

        const targetId = explicitTarget
            || `${prefix}-${identifier}`;

        const target = getElementById(targetId);

        if (!target) {
            return;
        }

        const shouldExpand = target.hidden;

        updateDisclosure(target, shouldExpand);

    }


    function closeDetails(prefix, identifier) {

        const targetId = `${prefix}-${identifier}`;

        const target = getElementById(targetId);

        if (!target) {
            return;
        }

        const controls = queryAll("[aria-controls]");

        const trigger = controls.find((control) => {

            return (
                control.getAttribute("aria-controls")
                === targetId
            );

        });

        updateDisclosure(target, false);

        if (trigger) {

            trigger.focus({
                preventScroll: true
            });

        }

    }


    function toggleGenericDetails(button) {

        const rawTarget = button.getAttribute(
            "data-toggle-details"
        );

        const targetId = (
            button.getAttribute("aria-controls")
            || rawTarget
            || ""
        ).replace(/^#/, "");

        const target = getElementById(targetId);

        if (!target) {
            return;
        }

        updateDisclosure(target, target.hidden);

    }


    /* ======================================================
       07. AUTOMATION RESULT FILTERS
       ====================================================== */

    function initializeAutomationFilters() {

        const searchInput = query(
            "#automation-result-search"
        );

        const statusSelect = query(
            "#automation-result-status"
        );

        const rows = queryAll(
            "[data-automation-result-row]"
        );

        const visibleCount = query(
            "#automation-visible-count"
        );

        const emptyState = query(
            "#automation-results-empty"
        );

        if (!rows.length) {
            return;
        }

        const indexedRows = rows.map((row) => ({

            element: row,

            text: normalizeText(row.textContent),

            status: row.getAttribute(
                "data-result-status"
            ) || ""

        }));

        function applyFilters() {

            const search = normalizeText(
                searchInput ? searchInput.value : ""
            );

            const selectedStatus = statusSelect
                ? statusSelect.value
                : "";

            let count = 0;

            indexedRows.forEach((item) => {

                const matchesSearch = (
                    !search
                    || item.text.includes(search)
                );

                const matchesStatus = (
                    !selectedStatus
                    || item.status === selectedStatus
                );

                const visible = (
                    matchesSearch && matchesStatus
                );

                item.element.hidden = !visible;

                if (visible) {

                    count += 1;

                }

            });

            if (visibleCount) {

                visibleCount.textContent = String(count);

            }

            if (emptyState) {

                emptyState.hidden = count !== 0;

            }

        }

        if (searchInput) {

            searchInput.addEventListener(

                "input",

                debounce(
                    applyFilters,
                    CONFIG.searchDelay
                )

            );

        }

        if (statusSelect) {

            statusSelect.addEventListener(
                "change",
                applyFilters
            );

        }

        applyFilters();

    }


    /* ======================================================
       08. RETENTION POLICY FORM
       ====================================================== */

    function initializePolicyForm() {

        const expirationAction = query(
            '[name="expiration_action"]'
        );

        const automaticArchive = query(
            '[name="automatic_archive"]'
        );

        if (!expirationAction || !automaticArchive) {
            return;
        }

        function synchronizeAutomaticArchive() {

            const archiveAllowed = (
                expirationAction.value === "archive"
            );

            if (!archiveAllowed) {

                automaticArchive.checked = false;

            }

            automaticArchive.disabled = !archiveAllowed;

            const wrapper = automaticArchive.closest(
                ".lifecycle-checkbox-field, "
                + ".lifecycle-checkbox, "
                + ".lifecycle-checkbox-wrapper"
            );

            if (wrapper) {

                wrapper.setAttribute(
                    "aria-disabled",
                    String(!archiveAllowed)
                );

            }

        }

        expirationAction.addEventListener(
            "change",
            synchronizeAutomaticArchive
        );

        synchronizeAutomaticArchive();

    }


    /* ======================================================
       09. REQUEST CREATION FORM
       ====================================================== */

    function initializeRequestForm() {

        const deleteConfirmation = query(
            '[name="confirm_delete"]'
        );

        if (!deleteConfirmation) {
            return;
        }

        const form = deleteConfirmation.closest("form");

        if (!form) {
            return;
        }

        const actionFields = queryAll(
            '[name="action"]',
            form
        );

        if (!actionFields.length) {
            return;
        }

        function getSelectedAction() {

            const checked = actionFields.find(
                (field) => field.checked
            );

            if (checked) {
                return checked.value;
            }

            return actionFields[0].value;

        }

        function synchronizeDeleteConfirmation() {

            const isDelete = (
                getSelectedAction() === "delete"
            );

            const container = deleteConfirmation.closest(
                "[data-delete-confirmation], "
                + ".lifecycle-delete-confirmation, "
                + ".lifecycle-checkbox-field, "
                + ".lifecycle-checkbox-wrapper"
            );

            if (container) {

                container.hidden = !isDelete;

            }

            deleteConfirmation.required = isDelete;

            deleteConfirmation.disabled = !isDelete;

            if (!isDelete) {

                deleteConfirmation.checked = false;

            }

        }

        actionFields.forEach((field) => {

            field.addEventListener(
                "change",
                synchronizeDeleteConfirmation
            );

        });

        synchronizeDeleteConfirmation();

    }


    /* ======================================================
       10. DELETION CONFIRMATION WORD
       ====================================================== */

    function initializeDeletionConfirmation() {

        const fields = queryAll(
            '[name="confirmation_text"]'
        );

        fields.forEach((field) => {

            const form = field.closest("form");

            if (!form) {
                return;
            }

            const action = form.getAttribute(
                "data-expected-action"
            );

            const isDelete = (
                action === "delete"
                || field.required
                || field.getAttribute(
                    "data-delete-confirmation"
                ) === "true"
            );

            if (!isDelete) {
                return;
            }

            function validateConfirmation() {

                const value = field.value.trim();

                if (
                    value !== CONFIG.deleteConfirmationWord
                ) {

                    field.setCustomValidity(
                        "Введите слово УДАЛИТЬ "
                        + "для подтверждения операции."
                    );

                } else {

                    field.setCustomValidity("");

                }

            }

            field.addEventListener(
                "input",
                validateConfirmation
            );

            field.addEventListener(
                "change",
                validateConfirmation
            );

            validateConfirmation();

        });

    }


    /* ======================================================
       11. CONFIRMATION DIALOG
       ====================================================== */

    function createConfirmationDialog() {

        if (
            confirmationDialog
            && confirmationDialog.isConnected
        ) {

            return confirmationDialog;

        }

        const dialog = createElement(
            "dialog",
            "lifecycle-confirm-dialog"
        );

        if (typeof dialog.showModal !== "function") {

            return null;

        }

        dialog.setAttribute(
            "aria-labelledby",
            "lifecycle-confirm-title"
        );

        dialog.setAttribute(
            "aria-describedby",
            "lifecycle-confirm-message"
        );

        const content = createElement(
            "div",
            "lifecycle-confirm-content"
        );

        const icon = createElement(
            "div",
            "lifecycle-confirm-icon",
            "!"
        );

        icon.setAttribute("aria-hidden", "true");

        const title = createElement(
            "h2",
            "lifecycle-confirm-title"
        );

        title.id = "lifecycle-confirm-title";

        const message = createElement(
            "p",
            "lifecycle-confirm-message"
        );

        message.id = "lifecycle-confirm-message";

        const actions = createElement(
            "div",
            "lifecycle-confirm-actions"
        );

        const cancelButton = createElement(
            "button",
            "btn btn-secondary",
            "Отмена"
        );

        cancelButton.type = "button";

        cancelButton.dataset.confirmCancel = "true";

        const confirmButton = createElement(
            "button",
            "btn btn-primary",
            "Подтвердить"
        );

        confirmButton.type = "button";

        confirmButton.dataset.confirmAccept = "true";

        actions.append(
            cancelButton,
            confirmButton
        );

        content.append(
            icon,
            title,
            message,
            actions
        );

        dialog.appendChild(content);

        root.appendChild(dialog);

        cancelButton.addEventListener("click", () => {

            dialog.close("cancel");

        });

        confirmButton.addEventListener("click", () => {

            dialog.close("confirm");

        });

        dialog.addEventListener("cancel", (event) => {

            event.preventDefault();

            dialog.close("cancel");

        });

        dialog.addEventListener("close", () => {

            const accepted = (
                dialog.returnValue === "confirm"
            );

            const resolver = confirmationResolver;

            const trigger = confirmationTrigger;

            confirmationResolver = null;

            confirmationTrigger = null;

            confirmationPending = false;

            if (
                trigger
                && trigger.isConnected
                && typeof trigger.focus === "function"
            ) {

                trigger.focus({
                    preventScroll: true
                });

            }

            if (resolver) {

                resolver(accepted);

            }

        });

        confirmationDialog = dialog;

        return confirmationDialog;

    }


    function requestConfirmation(options = {}) {

        if (confirmationPending) {

            return Promise.resolve(false);

        }

        const settings = {

            title: options.title
                || "Подтверждение действия",

            message: options.message
                || "Продолжить выполнение операции?",

            confirmLabel: options.confirmLabel
                || "Подтвердить",

            danger: Boolean(options.danger)

        };

        const dialog = createConfirmationDialog();

        if (!dialog) {

            return Promise.resolve(

                window.confirm(
                    `${settings.title}\n\n${settings.message}`
                )

            );

        }

        const title = query(
            "#lifecycle-confirm-title",
            dialog
        );

        const message = query(
            "#lifecycle-confirm-message",
            dialog
        );

        const confirmButton = query(
            "[data-confirm-accept]",
            dialog
        );

        const cancelButton = query(
            "[data-confirm-cancel]",
            dialog
        );

        title.textContent = settings.title;

        message.textContent = settings.message;

        confirmButton.textContent = settings.confirmLabel;

        confirmButton.classList.toggle(
            "btn-danger",
            settings.danger
        );

        confirmButton.classList.toggle(
            "btn-primary",
            !settings.danger
        );

        dialog.classList.toggle(
            "is-danger",
            settings.danger
        );

        confirmationPending = true;

        confirmationTrigger = document.activeElement;

        return new Promise((resolve) => {

            confirmationResolver = resolve;

            try {

                dialog.returnValue = "";

                dialog.showModal();

                cancelButton.focus();

            } catch (error) {

                confirmationResolver = null;

                confirmationTrigger = null;

                confirmationPending = false;

                resolve(

                    window.confirm(
                        `${settings.title}\n\n`
                        + settings.message
                    )

                );

            }

        });

    }


    /* ======================================================
       12. FORM SUBMISSION UTILITIES
       ====================================================== */

    function getSubmitControls(form) {

        return Array.from(form.elements).filter(

            (element) => {

                return (

                    element instanceof HTMLButtonElement
                    && element.type === "submit"

                ) || (

                    element instanceof HTMLInputElement
                    && (
                        element.type === "submit"
                        || element.type === "image"
                    )

                );

            }

        );

    }


    function resolveSubmitter(event, form) {

        if (event.submitter) {

            return event.submitter;

        }

        const active = document.activeElement;

        if (
            active
            && active.form === form
            && getSubmitControls(form).includes(active)
        ) {

            return active;

        }

        return null;

    }


    function getConfirmationOptions(form, submitter) {

        const buttonMessage = submitter
            ? submitter.getAttribute("data-confirm")
            : null;

        const formMessage = form.getAttribute(
            "data-confirm"
        );

        const explicitMessage = (
            buttonMessage || formMessage
        );

        const endpoint = new URL(

            form.action || window.location.href,

            window.location.href

        ).pathname.replace(/\/+$/, "");

        const expectedAction = (
            form.getAttribute("data-expected-action")
            || ""
        );

        const confirmationText = query(
            '[name="confirmation_text"]',
            form
        );

        const isExecution = endpoint.endsWith(
            "/execute"
        );

        const isDelete = (

            expectedAction === "delete"

            || (

                confirmationText

                && confirmationText.value.trim()
                    === CONFIG.deleteConfirmationWord

            )

        );

        const danger = (

            isExecution && isDelete

        ) || (

            form.getAttribute("data-confirm-danger")
                === "true"

        ) || (

            submitter

            && submitter.getAttribute(
                "data-confirm-danger"
            ) === "true"

        );

        if (explicitMessage) {

            return {

                title: (
                    submitter
                    && submitter.getAttribute(
                        "data-confirm-title"
                    )
                ) || form.getAttribute(
                    "data-confirm-title"
                ) || "Подтверждение действия",

                message: explicitMessage === "true"
                    ? "Продолжить выполнение операции?"
                    : explicitMessage,

                confirmLabel: danger
                    ? "Подтвердить удаление"
                    : "Подтвердить",

                danger

            };

        }

        if (isExecution) {

            if (isDelete) {

                return {

                    title: "Подтверждение удаления",

                    message:
                        "Будет отправлен запрос "
                        + "на выполнение подтверждённого "
                        + "удаления физического файла. "
                        + "Операция может быть необратимой. "
                        + "Продолжить?",

                    confirmLabel: "Выполнить удаление",

                    danger: true

                };

            }

            return {

                title: "Исполнение запроса",

                message:
                    "Будет запущено исполнение "
                    + "подтверждённой операции. "
                    + "Состояние файлов может измениться. "
                    + "Продолжить?",

                confirmLabel: "Выполнить",

                danger: false

            };

        }

        if (endpoint.endsWith("/approve")) {

            return {

                title: "Согласование запроса",

                message:
                    "Подтвердить запрос "
                    + "для последующего исполнения?",

                confirmLabel: "Согласовать",

                danger: false

            };

        }

        if (endpoint.endsWith("/reject")) {

            return {

                title: "Отклонение запроса",

                message:
                    "Отклонить запрос "
                    + "с указанным комментарием?",

                confirmLabel: "Отклонить",

                danger: false

            };

        }

        if (endpoint.endsWith("/cancel")) {

            return {

                title: "Отмена запроса",

                message:
                    "Отменить запрос "
                    + "с указанной причиной?",

                confirmLabel: "Отменить запрос",

                danger: false

            };

        }

        if (endpoint.endsWith("/state")) {

            return {

                title: "Изменение правила хранения",

                message:
                    "Изменить состояние "
                    + "выбранного правила хранения?",

                confirmLabel: "Изменить состояние",

                danger: false

            };

        }

        if (
            form.id === "lifecycle-automation-form"
            && submitter
            && submitter.id === "automation-run-button"
        ) {

            return {

                title: "Запуск автоматизации",

                message:
                    "Система проверит кандидатов "
                    + "и сформирует запросы "
                    + "на архивирование. "
                    + "Физические файлы на этом этапе "
                    + "изменяться не будут.",

                confirmLabel: "Запустить обработку",

                danger: false

            };

        }

        return null;

    }


    /* ======================================================
       13. LOADING STATE
       ====================================================== */

    function setFormLoading(form, submitter) {

        if (submittingForms.has(form)) {
            return;
        }

        submittingForms.add(form);

        form.setAttribute("aria-busy", "true");

        const controls = getSubmitControls(form);

        const snapshot = controls.map((control) => ({

            control,

            disabled: control.disabled,

            loading: control.classList.contains(
                "is-loading"
            ),

            ariaDisabled: control.getAttribute(
                "aria-disabled"
            )

        }));

        formSnapshots.set(form, snapshot);

        controls.forEach((control) => {

            control.setAttribute(
                "aria-disabled",
                "true"
            );

        });

        if (submitter) {

            submitter.classList.add("is-loading");

        }

        /*
         * Important:
         *
         * Do not disable the clicked submit button
         * synchronously during the submit event.
         *
         * Otherwise its name/value may be excluded
         * from the submitted form data.
         *
         * This is especially important for the
         * automation form, which has two submit modes.
         */

        window.setTimeout(() => {

            if (!submittingForms.has(form)) {
                return;
            }

            controls.forEach((control) => {

                control.disabled = true;

            });

        }, 0);

    }


    function resetFormLoading(form) {

        const snapshot = formSnapshots.get(form);

        if (snapshot) {

            snapshot.forEach((item) => {

                item.control.disabled = item.disabled;

                item.control.classList.toggle(
                    "is-loading",
                    item.loading
                );

                if (item.ariaDisabled === null) {

                    item.control.removeAttribute(
                        "aria-disabled"
                    );

                } else {

                    item.control.setAttribute(
                        "aria-disabled",
                        item.ariaDisabled
                    );

                }

            });

        }

        form.removeAttribute("aria-busy");

        formSnapshots.delete(form);

        submittingForms.delete(form);

        confirmedForms.delete(form);

        pendingConfirmationForms.delete(form);

    }


    /* ======================================================
       14. SAFE FORM RESUBMISSION
       ====================================================== */

    function submitConfirmedForm(form, submitter) {

        if (!form.isConnected) {
            return;
        }

        if (!form.reportValidity()) {
            return;
        }

        if (typeof form.requestSubmit !== "function") {

            showToast(

                "Браузер не поддерживает "
                + "безопасную повторную отправку формы. "
                + "Используйте актуальную версию браузера.",

                "error"

            );

            return;

        }

        confirmedForms.add(form);

        try {

            if (
                submitter
                && submitter.isConnected
                && submitter.form === form
                && !submitter.disabled
            ) {

                form.requestSubmit(submitter);

            } else {

                form.requestSubmit();

            }

        } catch (error) {

            resetFormLoading(form);

            showToast(
                "Не удалось отправить форму.",
                "error"
            );

        } finally {

            confirmedForms.delete(form);

        }

    }


    /* ======================================================
       15. FORM SUBMISSION HANDLER
       ====================================================== */

    async function handleFormSubmit(event) {

        const form = event.target;

        if (!(form instanceof HTMLFormElement)) {
            return;
        }

        if (!root.contains(form)) {
            return;
        }

        if (event.defaultPrevented) {
            return;
        }

        if (form.method.toLowerCase() !== "post") {
            return;
        }

        if (submittingForms.has(form)) {

            event.preventDefault();

            return;

        }

        if (pendingConfirmationForms.has(form)) {

            event.preventDefault();

            return;

        }

        const submitter = resolveSubmitter(
            event,
            form
        );

        if (confirmedForms.has(form)) {

            setFormLoading(
                form,
                submitter
            );

            return;

        }

        const options = getConfirmationOptions(
            form,
            submitter
        );

        if (!options) {

            setFormLoading(
                form,
                submitter
            );

            return;

        }

        event.preventDefault();

        pendingConfirmationForms.add(form);

        let confirmed = false;

        try {

            confirmed = await requestConfirmation(
                options
            );

        } finally {

            pendingConfirmationForms.delete(form);

        }

        if (!confirmed) {
            return;
        }

        submitConfirmedForm(
            form,
            submitter
        );

    }


    /* ======================================================
       16. DATE FILTER VALIDATION
       ====================================================== */

    function initializeDateFilters() {

        const dateFrom = query(
            '[name="date_from"]'
        );

        const dateTo = query(
            '[name="date_to"]'
        );

        if (!dateFrom || !dateTo) {
            return;
        }

        function validateDates() {

            if (
                dateFrom.value
                && dateTo.value
                && dateFrom.value > dateTo.value
            ) {

                dateTo.setCustomValidity(

                    "Дата окончания не может "
                    + "быть раньше даты начала."

                );

            } else {

                dateTo.setCustomValidity("");

            }

        }

        dateFrom.addEventListener(
            "change",
            validateDates
        );

        dateTo.addEventListener(
            "change",
            validateDates
        );

        validateDates();

    }


    /* ======================================================
       17. AUTOMATION FORM
       ====================================================== */

    function initializeAutomationForm() {

        const form = query(
            "#lifecycle-automation-form"
        );

        if (!form) {
            return;
        }

        const batchLimit = query(
            '[name="batch_limit"]',
            form
        );

        if (batchLimit) {

            batchLimit.addEventListener(
                "input",
                () => {

                    batchLimit.setCustomValidity("");

                }
            );

        }

        /*
         * Explicitly preserve the two submission modes.
         *
         * Pressing Enter inside an input field should
         * default to the non-mutating preview mode.
         */

        form.addEventListener("keydown", (event) => {

            if (event.key !== "Enter") {
                return;
            }

            if (
                event.isComposing
                || event.ctrlKey
                || event.altKey
                || event.shiftKey
                || event.metaKey
            ) {

                return;

            }

            if (
                !(event.target instanceof HTMLInputElement)
            ) {

                return;

            }

            if (
                ![
                    "number",
                    "text",
                    "search"
                ].includes(event.target.type)
            ) {

                return;

            }

            const previewButton = query(
                "#automation-preview-button",
                form
            );

            if (
                !previewButton
                || previewButton.disabled
                || typeof form.requestSubmit !== "function"
            ) {

                return;

            }

            event.preventDefault();

            form.requestSubmit(previewButton);

        });

    }


    /* ======================================================
       18. FORM STATE RESTORATION
       ====================================================== */

    function initializePageRestoration() {

        window.addEventListener("pageshow", () => {

            queryAll("form").forEach((form) => {

                if (submittingForms.has(form)) {

                    resetFormLoading(form);

                }

            });

        });

    }


    /* ======================================================
       19. GLOBAL CLICK HANDLER
       ====================================================== */

    function handleClick(event) {

        if (!isElement(event.target)) {
            return;
        }

        const button = event.target.closest(

            "[data-copy-text], "
            + "[data-copy-target], "
            + "[data-archive-details], "
            + "[data-archive-close], "
            + "[data-audit-details], "
            + "[data-audit-close], "
            + "[data-toggle-details]"

        );

        if (!button || !root.contains(button)) {
            return;
        }

        if (
            button.disabled
            || button.getAttribute("aria-disabled")
                === "true"
        ) {

            return;

        }

        if (
            button.hasAttribute("data-copy-text")
            || button.hasAttribute("data-copy-target")
        ) {

            event.preventDefault();

            void handleCopy(button);

            return;

        }

        if (
            button.hasAttribute("data-archive-details")
        ) {

            event.preventDefault();

            toggleDetails(

                button,

                "archive-details",

                "data-archive-details"

            );

            return;

        }

        if (
            button.hasAttribute("data-archive-close")
        ) {

            event.preventDefault();

            closeDetails(

                "archive-details",

                button.getAttribute(
                    "data-archive-close"
                )

            );

            return;

        }

        if (
            button.hasAttribute("data-audit-details")
        ) {

            event.preventDefault();

            toggleDetails(

                button,

                "audit-details",

                "data-audit-details"

            );

            return;

        }

        if (
            button.hasAttribute("data-audit-close")
        ) {

            event.preventDefault();

            closeDetails(

                "audit-details",

                button.getAttribute(
                    "data-audit-close"
                )

            );

            return;

        }

        if (
            button.hasAttribute("data-toggle-details")
        ) {

            event.preventDefault();

            toggleGenericDetails(button);

        }

    }


    /* ======================================================
       20. KEYBOARD ACCESSIBILITY
       ====================================================== */

    function handleKeyboard(event) {

        if (event.key !== "Escape") {
            return;
        }

        if (
            confirmationDialog
            && confirmationDialog.open
        ) {

            return;

        }

        if (!isElement(event.target)) {
            return;
        }

        const details = event.target.closest(

            ".lifecycle-archive-details-row, "
            + ".lifecycle-audit-details-row"

        );

        if (!details || details.hidden) {
            return;
        }

        const trigger = queryAll(
            "[aria-controls]"
        ).find((element) => {

            return (
                element.getAttribute("aria-controls")
                === details.id
            );

        });

        updateDisclosure(details, false);

        if (trigger) {

            trigger.focus({
                preventScroll: true
            });

        }

    }


    /* ======================================================
       21. INITIAL DISCLOSURE STATE
       ====================================================== */

    function initializeDisclosures() {

        const controls = queryAll(

            "[data-archive-details], "
            + "[data-audit-details], "
            + "[data-toggle-details]"

        );

        controls.forEach((control) => {

            const targetId = control.getAttribute(
                "aria-controls"
            );

            if (!targetId) {
                return;
            }

            const target = getElementById(targetId);

            if (!target) {
                return;
            }

            control.setAttribute(

                "aria-expanded",

                String(!target.hidden)

            );

        });

    }


    /* ======================================================
       22. INITIALIZATION
       ====================================================== */

    function initialize() {

        root = document.querySelector(
            ".lifecycle-page"
        );

        if (!root) {
            return;
        }

        if (
            root.dataset.lifecycleInitialized === "true"
        ) {

            return;

        }

        root.dataset.lifecycleInitialized = "true";

        initializeDisclosures();

        initializeAutomationFilters();

        initializePolicyForm();

        initializeRequestForm();

        initializeDeletionConfirmation();

        initializeDateFilters();

        initializeAutomationForm();

        initializePageRestoration();

        root.addEventListener(
            "click",
            handleClick
        );

        root.addEventListener(
            "submit",
            handleFormSubmit
        );

        root.addEventListener(
            "keydown",
            handleKeyboard
        );

    }


    /* ======================================================
       23. APPLICATION ENTRY POINT
       ====================================================== */

    if (document.readyState === "loading") {

        document.addEventListener(

            "DOMContentLoaded",

            initialize,

            { once: true }

        );

    } else {

        initialize();

    }

})();