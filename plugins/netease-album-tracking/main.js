(() => {
    const storageKey = "mjm-album-tracking.connection";
    const controlsId = "mjm-album-tracking-controls";
    const stateKey = "__mjmAlbumTrackingCleanup";
    window[stateKey]?.();

    function connection() {
        try {
            return JSON.parse(localStorage.getItem(storageKey)) || {port: 8081, token: ""};
        } catch {
            return {port: 8081, token: ""};
        }
    }

    // The 3.1.44 album header renders an h2 next to the album collect action.
    // Read the album object from the header's React ancestors to keep aliases
    // and decorative text out of the task and to verify the requested ID.
    function currentAlbum() {
        const route = location.hash.slice(1) || location.pathname;
        const routeId = route.match(/^\/?album\/(\d+)(?:[/?#]|$)/)?.[1];
        for (const collect of document.querySelectorAll('[data-testid="tid_album_collect_btn"]')) {
            const heading = collect.closest(".info")?.querySelector("h2.title");
            if (!heading?.getClientRects().length) continue;
            const fiberKey = Object.keys(heading).find(key =>
                key.startsWith("__reactFiber$") || key.startsWith("__reactInternalInstance$")
            );
            let album;
            let pageId;
            for (let fiber = heading[fiberKey]; fiber; fiber = fiber.return) {
                const props = fiber.memoizedProps;
                if (!album && props?.album?.name && props.album.id != null) album = props.album;
                if (props?.id != null && Object.prototype.hasOwnProperty.call(props, "album")) {
                    pageId = String(props.id);
                    break;
                }
            }
            if (!album || String(album.id) !== (routeId || pageId)) continue;
            if (pageId && String(album.id) !== pageId) continue;
            const artists = Array.isArray(album.artists) && album.artists.length
                ? album.artists : [album.artist];
            return {
                heading,
                album: {
                    id: String(album.id),
                    title: album.name,
                    artists: artists.map(artist => artist?.name).filter(Boolean),
                },
            };
        }
        return null;
    }

    async function request(operation, payload) {
        const {port, token} = connection();
        if (!/^\d{1,5}$/.test(String(port)) || port < 1 || port > 65535 || !token) {
            throw new Error("请先在连接设置中填写端口和配对凭据。");
        }
        const base = `http://127.0.0.1:${port}`;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 4000);
        try {
            const response = await fetch(`${base}/api/album-tracking/${operation}`, {
                method: payload ? "POST" : "GET",
                credentials: "omit",
                redirect: "error",
                headers: {
                    Authorization: `Bearer ${token}`,
                    ...(payload ? {"Content-Type": "application/json"} : {}),
                },
                body: payload ? JSON.stringify(payload) : undefined,
                signal: controller.signal,
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "任务请求失败。");
            return {result, base};
        } catch (error) {
            if (error instanceof TypeError || error.name === "AbortError") {
                throw new Error("无法连接监控工具，请确认程序已启动并检查端口。");
            }
            throw error;
        } finally {
            clearTimeout(timeout);
        }
    }

    function element(tag, label, parent) {
        const node = document.createElement(tag);
        node.textContent = label;
        if (tag === "button") node.type = "button";
        parent.append(node);
        return node;
    }

    function mount(heading, albumId) {
        const controls = document.createElement("div");
        controls.id = controlsId;
        controls.dataset.albumId = albumId;
        controls.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:5px 0 8px;font:13px system-ui;color:inherit";
        heading.after(controls);
        const direct = element("button", "一键建立追踪任务", controls);
        const options = element("details", "", controls);
        element("summary", "追踪选项", options);
        const select = element("select", "", options);
        select.setAttribute("aria-label", "追踪模板");
        const useTemplate = element("button", "用选中模板创建", options);
        const edit = element("button", "编辑后创建", options);
        const settings = element("details", "", options);
        element("summary", "连接设置", settings);
        const port = element("input", "", element("label", "端口 ", settings));
        port.type = "number";
        port.min = "1";
        port.max = "65535";
        const token = element("input", "", element("label", "配对凭据 ", settings));
        token.type = "password";
        const save = element("button", "保存连接", settings);
        const status = element("span", "", controls);
        status.setAttribute("role", "status");

        for (const control of controls.querySelectorAll("button, input, select")) {
            control.style.cssText = "font:inherit;color:inherit;background:transparent;border:1px solid currentColor;border-radius:5px;padding:4px 8px;margin:2px";
        }
        const config = connection();
        port.value = config.port;
        token.value = config.token;
        function resetOptions() {
            select.replaceChildren(new Option("默认模板", ""));
            useTemplate.disabled = true;
        }
        resetOptions();

        async function loadTemplates() {
            resetOptions();
            try {
                const {result} = await request("templates");
                for (const template of result) {
                    select.add(new Option(template.label + (template.is_default ? "（默认）" : ""), template.id));
                }
                useTemplate.disabled = !result.length;
                status.textContent = "";
            } catch (error) {
                status.textContent = error.message;
            }
        }

        options.addEventListener("toggle", () => {
            if (options.open) loadTemplates();
        });
        save.onclick = () => {
            if (!port.checkValidity() || !port.value || !token.value.trim()) {
                status.textContent = "请填写有效端口和配对凭据。";
                return;
            }
            localStorage.setItem(storageKey, JSON.stringify({port: Number(port.value), token: token.value.trim()}));
            loadTemplates();
        };

        let busy = false;
        async function track(template, editFirst) {
            if (busy) return;
            const current = currentAlbum();
            if (current?.heading !== heading || current.album.id !== albumId) return;
            try {
                busy = true;
                direct.disabled = true;
                status.textContent = "正在处理…";
                const {result, base} = await request("track", {
                    album: current.album,
                    template_id: template ? Number(template) : null,
                    edit: editFirst,
                });
                if (result.status === "created") {
                    status.textContent = `已创建「${result.name}」`;
                } else if (result.status === "edit" && /^\/\?album_draft=[\w-]+$/.test(result.path)) {
                    await betterncm.ncm.openUrl(base + result.path);
                    status.textContent = "已打开监控任务表单。";
                }
            } catch (error) {
                status.textContent = error.message;
            } finally {
                busy = false;
                direct.disabled = false;
            }
        }
        direct.onclick = () => track(null, false);
        useTemplate.onclick = () => track(select.value, false);
        edit.onclick = () => track(select.value, true);
    }

    function sync() {
        const current = currentAlbum();
        const controls = document.getElementById(controlsId);
        if (current && controls?.previousElementSibling === current.heading &&
            controls.dataset.albumId === current.album.id) return;
        controls?.remove();
        if (current) mount(current.heading, current.album.id);
    }

    let frame = 0;
    function queueSync() {
        if (frame) return;
        frame = requestAnimationFrame(() => {
            frame = 0;
            sync();
        });
    }
    const observer = new MutationObserver(queueSync);
    observer.observe(document.documentElement, {subtree: true, childList: true, characterData: true});
    window.addEventListener("hashchange", queueSync);
    window[stateKey] = () => {
        observer.disconnect();
        cancelAnimationFrame(frame);
        window.removeEventListener("hashchange", queueSync);
        document.getElementById(controlsId)?.remove();
    };
    queueSync();
})();
