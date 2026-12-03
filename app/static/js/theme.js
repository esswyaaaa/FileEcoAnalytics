/* ==================================================
   FileEco Analytics
   Theme Manager
   ================================================== */

(function () {
    "use strict";

    const STORAGE_KEY = "fileeco.theme";

    const DEFAULT_THEME = "dark";

    const VALID_THEMES = [
        "light",
        "dark",
        "system"
    ];

    const root = document.documentElement;

    const systemTheme = window.matchMedia(
        "(prefers-color-scheme: dark)"
    );

    let transitionTimer = null;

    let currentPreference = DEFAULT_THEME;


    /* Проверка значения темы */

    function isValidTheme(theme) {
        return VALID_THEMES.includes(theme);
    }


    /* Получение сохранённой темы */

    function getSavedTheme() {
        try {
            const savedTheme = localStorage.getItem(
                STORAGE_KEY
            );

            if (isValidTheme(savedTheme)) {
                return savedTheme;
            }
        } catch (error) {
            // Приложение продолжит работать,
            // даже если LocalStorage недоступен.
        }

        return DEFAULT_THEME;
    }


    /* Сохранение выбранной темы */

    function saveTheme(theme) {
        try {
            localStorage.setItem(
                STORAGE_KEY,
                theme
            );
        } catch (error) {
            // Смена темы доступна без сохранения.
        }
    }


    /* Определение фактической темы */

    function resolveTheme(theme) {
        if (theme === "system") {
            return systemTheme.matches
                ? "dark"
                : "light";
        }

        return theme;
    }


    /* Обновление элементов управления */

    function updateControls() {
        const controls = document.querySelectorAll(
            "[data-theme-value]"
        );

        controls.forEach(function (control) {
            const selected =
                control.dataset.themeValue ===
                currentPreference;

            control.classList.toggle(
                "is-active",
                selected
            );

            control.setAttribute(
                "aria-pressed",
                String(selected)
            );
        });

        const toggles = document.querySelectorAll(
            "[data-theme-toggle]"
        );

        const resolvedTheme = resolveTheme(
            currentPreference
        );

        toggles.forEach(function (toggle) {
            const label =
                resolvedTheme === "dark"
                    ? "Включить светлую тему"
                    : "Включить тёмную тему";

            toggle.setAttribute(
                "aria-label",
                label
            );

            toggle.setAttribute(
                "data-tooltip",
                label
            );
        });
    }


    /* Применение темы */

    function applyTheme(theme, options = {}) {
        if (!isValidTheme(theme)) {
            theme = DEFAULT_THEME;
        }

        const persist = options.persist !== false;
        const animate = options.animate === true;

        currentPreference = theme;

        const resolvedTheme = resolveTheme(theme);

        if (transitionTimer !== null) {
            window.clearTimeout(transitionTimer);
        }

        if (animate) {
            root.classList.add("theme-transition");
        }

        root.dataset.theme = resolvedTheme;
        root.dataset.themePreference = theme;

        if (persist) {
            saveTheme(theme);
        }

        updateControls();

        if (animate) {
            transitionTimer = window.setTimeout(
                function () {
                    root.classList.remove(
                        "theme-transition"
                    );

                    transitionTimer = null;
                },
                240
            );
        }

        document.dispatchEvent(
            new CustomEvent("fileeco:themechange", {
                detail: {
                    preference: theme,
                    resolvedTheme: resolvedTheme
                }
            })
        );
    }


    /* Переключение светлой и тёмной темы */

    function toggleTheme() {
        const resolvedTheme = resolveTheme(
            currentPreference
        );

        const nextTheme =
            resolvedTheme === "dark"
                ? "light"
                : "dark";

        applyTheme(nextTheme, {
            animate: true
        });
    }


    /* Первоначальная загрузка */

    applyTheme(getSavedTheme(), {
        persist: false,
        animate: false
    });


    /* Обработка нажатий */

    document.addEventListener(
        "click",
        function (event) {
            if (!(event.target instanceof Element)) {
                return;
            }

            const themeControl = event.target.closest(
                "[data-theme-value]"
            );

            if (themeControl) {
                const theme =
                    themeControl.dataset.themeValue;

                if (isValidTheme(theme)) {
                    applyTheme(theme, {
                        animate: true
                    });
                }

                return;
            }

            const themeToggle = event.target.closest(
                "[data-theme-toggle]"
            );

            if (themeToggle) {
                toggleTheme();
            }
        }
    );


    /* Реакция на изменение системной темы */

    function handleSystemThemeChange() {
        if (currentPreference === "system") {
            applyTheme("system", {
                persist: false,
                animate: true
            });
        }
    }

    if (
        typeof systemTheme.addEventListener ===
        "function"
    ) {
        systemTheme.addEventListener(
            "change",
            handleSystemThemeChange
        );
    } else if (
        typeof systemTheme.addListener ===
        "function"
    ) {
        systemTheme.addListener(
            handleSystemThemeChange
        );
    }


    /* Синхронизация темы между вкладками */

    window.addEventListener(
        "storage",
        function (event) {
            if (event.key === STORAGE_KEY) {
                const theme = isValidTheme(
                    event.newValue
                )
                    ? event.newValue
                    : DEFAULT_THEME;

                applyTheme(theme, {
                    persist: false,
                    animate: true
                });
            }
        }
    );


    /* Обновление после загрузки HTML */

    if (document.readyState === "loading") {
        document.addEventListener(
            "DOMContentLoaded",
            updateControls,
            { once: true }
        );
    } else {
        updateControls();
    }


    /* Публичный интерфейс модуля */

    window.FileEcoTheme = Object.freeze({
        getPreference: function () {
            return currentPreference;
        },

        getTheme: function () {
            return resolveTheme(currentPreference);
        },

        setTheme: function (theme) {
            if (!isValidTheme(theme)) {
                return false;
            }

            applyTheme(theme, {
                animate: true
            });

            return true;
        },

        toggle: toggleTheme
    });

})();