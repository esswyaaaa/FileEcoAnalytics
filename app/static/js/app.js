/* ==================================================
   FileEco Analytics
   Application Controller
   ================================================== */

(function () {
    "use strict";

    const SIDEBAR_STORAGE_KEY = "fileeco.sidebar";

    const mobileMedia = window.matchMedia(
        "(max-width: 900px)"
    );


    /* ==============================================
       1. Боковая навигация
       ============================================== */

    function initSidebar() {
        const shell = document.getElementById(
            "app-shell"
        );

        const sidebar = document.getElementById(
            "app-sidebar"
        );

        if (!shell || !sidebar) {
            return;
        }

        const workspace = shell.querySelector(
            ".app-workspace"
        );

        const toggles = document.querySelectorAll(
            "[data-sidebar-toggle]"
        );

        const closeControls = document.querySelectorAll(
            "[data-sidebar-close]"
        );

        let collapsed = false;
        let mobileOpen = false;
        let previousFocus = null;


        function loadState() {
            try {
                return localStorage.getItem(
                    SIDEBAR_STORAGE_KEY
                ) === "collapsed";
            } catch (error) {
                return false;
            }
        }


        function saveState() {
            try {
                localStorage.setItem(
                    SIDEBAR_STORAGE_KEY,
                    collapsed
                        ? "collapsed"
                        : "expanded"
                );
            } catch (error) {
                // Состояние сохраняется только
                // при доступном LocalStorage.
            }
        }


        function updateSidebar() {
            const mobile = mobileMedia.matches;

            shell.classList.toggle(
                "is-sidebar-collapsed",
                collapsed && !mobile
            );

            shell.classList.toggle(
                "is-sidebar-open",
                mobileOpen && mobile
            );

            document.body.classList.toggle(
                "is-mobile-menu-open",
                mobileOpen && mobile
            );

            sidebar.inert = mobile && !mobileOpen;

            if (workspace) {
                workspace.inert = mobile && mobileOpen;
            }

            const expanded = mobile
                ? mobileOpen
                : !collapsed;

            toggles.forEach(function (toggle) {
                toggle.setAttribute(
                    "aria-expanded",
                    String(expanded)
                );

                const label = mobile
                    ? (
                        mobileOpen
                            ? "Закрыть меню"
                            : "Открыть меню"
                    )
                    : (
                        collapsed
                            ? "Развернуть боковое меню"
                            : "Свернуть боковое меню"
                    );

                toggle.setAttribute(
                    "aria-label",
                    label
                );

                toggle.setAttribute(
                    "title",
                    label
                );
            });
        }


        function openMobileSidebar() {
            previousFocus = document.activeElement;

            mobileOpen = true;

            updateSidebar();

            const closeButton = sidebar.querySelector(
                "button[data-sidebar-close]"
            );

            if (closeButton) {
                closeButton.focus();
            }
        }


        function closeMobileSidebar(
            restoreFocus = true
        ) {
            if (!mobileOpen) {
                return;
            }

            mobileOpen = false;

            updateSidebar();

            if (
                restoreFocus &&
                previousFocus instanceof HTMLElement &&
                previousFocus.isConnected
            ) {
                previousFocus.focus();
            }

            previousFocus = null;
        }


        function toggleSidebar() {
            if (mobileMedia.matches) {
                if (mobileOpen) {
                    closeMobileSidebar();
                } else {
                    openMobileSidebar();
                }

                return;
            }

            collapsed = !collapsed;

            saveState();
            updateSidebar();
        }


        toggles.forEach(function (toggle) {
            toggle.addEventListener(
                "click",
                toggleSidebar
            );
        });


        closeControls.forEach(function (control) {
            control.addEventListener(
                "click",
                function () {
                    closeMobileSidebar();
                }
            );
        });


        sidebar.addEventListener(
            "click",
            function (event) {
                if (!(event.target instanceof Element)) {
                    return;
                }

                const link = event.target.closest(
                    "a.sidebar-link"
                );

                if (link && mobileMedia.matches) {
                    closeMobileSidebar(false);
                }
            }
        );


        /* Управление клавиатурой */

        document.addEventListener(
            "keydown",
            function (event) {
                if (!mobileOpen) {
                    return;
                }

                if (event.key === "Escape") {
                    event.preventDefault();

                    closeMobileSidebar();

                    return;
                }

                if (event.key !== "Tab") {
                    return;
                }

                const focusable = Array.from(
                    sidebar.querySelectorAll(
                        'a[href], button:not([disabled]), ' +
                        'input:not([type="hidden"]):not([disabled]), ' +
                        '[tabindex]:not([tabindex="-1"])'
                    )
                ).filter(function (element) {
                    return element.getClientRects().length > 0;
                });

                if (focusable.length === 0) {
                    return;
                }

                const first = focusable[0];

                const last = focusable[
                    focusable.length - 1
                ];

                if (
                    event.shiftKey &&
                    document.activeElement === first
                ) {
                    event.preventDefault();
                    last.focus();

                } else if (
                    !event.shiftKey &&
                    document.activeElement === last
                ) {
                    event.preventDefault();
                    first.focus();
                }
            }
        );


        /* Изменение размера окна */

        function handleViewportChange() {
            mobileOpen = false;

            updateSidebar();
        }

        if (
            typeof mobileMedia.addEventListener ===
            "function"
        ) {
            mobileMedia.addEventListener(
                "change",
                handleViewportChange
            );
        } else {
            mobileMedia.addListener(
                handleViewportChange
            );
        }


        collapsed = loadState();

        updateSidebar();
    }


    /* ==============================================
       2. Выпадающие меню
       ============================================== */

    function initDropdowns() {
        const menus = document.querySelectorAll(
            "details[data-theme-menu], " +
            "details[data-dropdown]"
        );

        if (menus.length === 0) {
            return;
        }


        function closeMenu(
            menu,
            restoreFocus = false
        ) {
            menu.open = false;

            if (restoreFocus) {
                const summary = menu.querySelector(
                    "summary"
                );

                if (summary) {
                    summary.focus();
                }
            }
        }


        document.addEventListener(
            "click",
            function (event) {
                if (!(event.target instanceof Element)) {
                    return;
                }

                menus.forEach(function (menu) {
                    if (
                        menu.open &&
                        !menu.contains(event.target)
                    ) {
                        closeMenu(menu);
                    }
                });

                const themeOption = event.target.closest(
                    "[data-theme-value]"
                );

                if (themeOption) {
                    const menu = themeOption.closest(
                        "details"
                    );

                    if (menu) {
                        closeMenu(menu, true);
                    }
                }
            }
        );


        menus.forEach(function (menu) {
            menu.addEventListener(
                "toggle",
                function () {
                    if (!menu.open) {
                        return;
                    }

                    menus.forEach(function (other) {
                        if (other !== menu) {
                            closeMenu(other);
                        }
                    });
                }
            );
        });


        document.addEventListener(
            "keydown",
            function (event) {
                if (event.key !== "Escape") {
                    return;
                }

                menus.forEach(function (menu) {
                    if (menu.open) {
                        closeMenu(menu, true);
                    }
                });
            }
        );
    }


    /* ==============================================
       3. Отображение и скрытие пароля
       ============================================== */

    function initPasswordToggles() {
        document.querySelectorAll(
            "[data-password-toggle]"
        ).forEach(function (button) {

            const targetId = button.getAttribute(
                "data-password-toggle"
            );

            const input = document.getElementById(
                targetId
            );

            if (
                !input ||
                !(input instanceof HTMLInputElement)
            ) {
                return;
            }


            button.addEventListener(
                "click",
                function () {
                    const visible =
                        input.type === "password";

                    input.type = visible
                        ? "text"
                        : "password";

                    button.classList.toggle(
                        "is-password-visible",
                        visible
                    );

                    button.setAttribute(
                        "aria-pressed",
                        String(visible)
                    );

                    button.setAttribute(
                        "aria-label",
                        visible
                            ? "Скрыть пароль"
                            : "Показать пароль"
                    );

                    button.setAttribute(
                        "title",
                        visible
                            ? "Скрыть пароль"
                            : "Показать пароль"
                    );
                }
            );

        });
    }


    /* ==============================================
       4. Копирование в буфер обмена
       ============================================== */

    function initCopyButtons() {
        document.addEventListener(
            "click",
            async function (event) {
                if (!(event.target instanceof Element)) {
                    return;
                }

                const button = event.target.closest(
                    "[data-copy-text]"
                );

                if (!button) {
                    return;
                }

                const value = button.getAttribute(
                    "data-copy-text"
                );

                if (!value) {
                    return;
                }

                try {
                    if (!navigator.clipboard) {
                        throw new Error(
                            "Clipboard unavailable"
                        );
                    }

                    await navigator.clipboard.writeText(
                        value
                    );

                    if (window.FileEcoToast) {
                        window.FileEcoToast.show(
                            "Скопировано в буфер обмена.",
                            "success"
                        );
                    }

                } catch (error) {
                    if (window.FileEcoToast) {
                        window.FileEcoToast.show(
                            "Не удалось скопировать данные.",
                            "error"
                        );
                    }
                }
            }
        );
    }


    /* ==============================================
       5. Состояние выполнения форм
       ============================================== */

    function initLoadingForms() {
        const activeForms = new Map();

        document.addEventListener(
            "submit",
            function (event) {
                const form = event.target;

                if (
                    !(form instanceof HTMLFormElement)
                ) {
                    return;
                }

                if (
                    !form.matches("[data-loading-form]")
                ) {
                    return;
                }

                if (event.defaultPrevented) {
                    return;
                }

                if (activeForms.has(form)) {
                    event.preventDefault();

                    return;
                }

                const submitter = event.submitter;

                const button = submitter ||
                    form.querySelector(
                        'button[type="submit"], ' +
                        'input[type="submit"]'
                    );

                const state = {
                    button: button,
                    label: null,
                    originalNodes: null,
                    hiddenSubmitter: null,
                    timer: null
                };

                activeForms.set(form, state);


                /*
                 * Сохраняем name и value кнопки,
                 * чтобы сервер получил их даже
                 * после блокировки элемента.
                 */

                if (submitter && submitter.name) {
                    const hidden = document.createElement(
                        "input"
                    );

                    hidden.type = "hidden";
                    hidden.name = submitter.name;
                    hidden.value = submitter.value;

                    form.appendChild(hidden);

                    state.hiddenSubmitter = hidden;
                }


                form.setAttribute(
                    "aria-busy",
                    "true"
                );

                form.classList.add("is-submitting");

                if (!button) {
                    return;
                }


                const loadingText =
                    button.getAttribute(
                        "data-loading-text"
                    ) ||
                    form.getAttribute(
                        "data-loading-text"
                    ) ||
                    "Выполняется...";


                /*
                 * Отложенное изменение кнопки
                 * не мешает штатной отправке формы.
                 */

                state.timer = window.setTimeout(
                    function () {
                        button.disabled = true;

                        button.classList.add(
                            "is-loading"
                        );

                        if (
                            button instanceof
                            HTMLInputElement
                        ) {
                            state.label = button.value;

                            button.value = loadingText;

                        } else {
                            state.originalNodes =
                                Array.from(
                                    button.childNodes
                                );

                            const spinner =
                                document.createElement(
                                    "span"
                                );

                            spinner.className = "spinner";

                            spinner.setAttribute(
                                "aria-hidden",
                                "true"
                            );

                            button.replaceChildren(
                                spinner,
                                document.createTextNode(
                                    loadingText
                                )
                            );
                        }
                    },
                    0
                );
            }
        );


        function resetForms() {
            activeForms.forEach(
                function (state, form) {

                    window.clearTimeout(state.timer);

                    form.removeAttribute("aria-busy");

                    form.classList.remove(
                        "is-submitting"
                    );

                    if (state.hiddenSubmitter) {
                        state.hiddenSubmitter.remove();
                    }

                    if (!state.button) {
                        return;
                    }

                    state.button.disabled = false;

                    state.button.classList.remove(
                        "is-loading"
                    );

                    if (state.label !== null) {
                        state.button.value =
                            state.label;
                    }

                    if (state.originalNodes !== null) {
                        state.button.replaceChildren(
                            ...state.originalNodes
                        );
                    }
                }
            );

            activeForms.clear();
        }


        /*
         * Восстанавливаем кнопки при возврате
         * на страницу через историю браузера.
         */

        window.addEventListener(
            "pageshow",
            resetForms
        );
    }


    /* ==============================================
       6. Модальные окна
       ============================================== */

    function initDialogs() {
        document.addEventListener(
            "click",
            function (event) {
                if (!(event.target instanceof Element)) {
                    return;
                }

                const opener = event.target.closest(
                    "[data-dialog-open]"
                );

                if (opener) {
                    const dialog = document.getElementById(
                        opener.getAttribute(
                            "data-dialog-open"
                        )
                    );

                    if (
                        dialog instanceof
                        HTMLDialogElement &&
                        !dialog.open
                    ) {
                        dialog.showModal();
                    }

                    return;
                }


                const closer = event.target.closest(
                    "[data-dialog-close]"
                );

                if (closer) {
                    const dialog = closer.closest(
                        "dialog"
                    );

                    if (dialog && dialog.open) {
                        dialog.close();
                    }
                }
            }
        );
    }


    /* ==============================================
       7. Запуск приложения
       ============================================== */

    function init() {
        initSidebar();
        initDropdowns();
        initPasswordToggles();
        initCopyButtons();
        initLoadingForms();
        initDialogs();
    }


    if (document.readyState === "loading") {
        document.addEventListener(
            "DOMContentLoaded",
            init,
            { once: true }
        );
    } else {
        init();
    }

})();