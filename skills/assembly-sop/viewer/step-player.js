import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
const clamp01 = (x) => Math.max(0, Math.min(1, x));
function evalEase(name, t) {
    const x = clamp01(t);
    if (name === 'linear')
        return x;
    if (name === 'inOutCubic') {
        return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
    }
    return 1 - Math.pow(1 - x, 3);
}
function makeGuideLine(fromVec, toVec) {
    const geom = new THREE.BufferGeometry().setFromPoints([fromVec, toVec]);
    const mat = new THREE.LineDashedMaterial({
        color: 0x60a5fa,
        dashSize: 2.2,
        gapSize: 1.6,
        transparent: true,
        opacity: 0.78,
    });
    const line = new THREE.Line(geom, mat);
    line.computeLineDistances();
    line.visible = false;
    return line;
}
function optimizeGlbScene(gltfScene, modelScale, stepIndex, stepSpec, partSpec) {
    gltfScene.scale.setScalar(modelScale);
    gltfScene.updateMatrixWorld(true);
    const isShell = partSpec.materialPreset === 'shell';
    const buckets = new Map();
    gltfScene.traverse((obj) => {
        const meshObj = obj;
        if (!meshObj.isMesh || !meshObj.geometry || !meshObj.material)
            return;
        const rawMat = meshObj.material;
        const hex = rawMat.color ? rawMat.color.getHexString() : 'cccccc';
        const key = `${hex}_${Math.round((rawMat.metalness ?? 0) * 100)}_${Math.round((rawMat.roughness ?? 0.5) * 100)}_${Math.round((rawMat.opacity ?? 1) * 100)}`;
        const geom = meshObj.geometry.index ? meshObj.geometry.toNonIndexed() : meshObj.geometry.clone();
        geom.applyMatrix4(meshObj.matrixWorld);
        if (!geom.attributes.normal) {
            geom.computeVertexNormals();
        }
        for (const attr of Object.keys(geom.attributes)) {
            if (attr !== 'position' && attr !== 'normal') {
                geom.deleteAttribute(attr);
            }
        }
        if (!buckets.has(key)) {
            const metalness = isShell ? 0.05 : (rawMat.metalness ?? 0.0);
            const roughness = isShell
                ? 0.54
                : (rawMat.metalness ?? 0) > 0.7
                    ? Math.min(Math.max(rawMat.roughness ?? 0.3, 0.2), 0.42)
                    : (rawMat.roughness ?? 0.45);
            const m = new THREE.MeshStandardMaterial({
                color: rawMat.color ? rawMat.color.clone() : new THREE.Color(0xcccccc),
                metalness,
                roughness,
                opacity: rawMat.opacity ?? 1.0,
                transparent: Boolean(rawMat.transparent),
                side: THREE.DoubleSide,
            });
            m.userData.origOpacity = m.opacity;
            m.userData.origTransparent = m.transparent;
            m.userData.origDepthWrite = m.depthWrite;
            m.userData.origEmissive = new THREE.Color(0x000000);
            buckets.set(key, { material: m, geometries: [] });
        }
        buckets.get(key).geometries.push(geom);
    });
    const group = new THREE.Group();
    group.name = stepSpec.id;
    const materials = [];
    for (const { material, geometries } of buckets.values()) {
        const merged = mergeGeometries(geometries, false);
        geometries.forEach((g) => g.dispose());
        if (!merged)
            continue;
        const mesh = new THREE.Mesh(merged, material);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.userData.stageIndex = stepIndex;
        mesh.userData.stageTitle = `Step ${stepSpec.step}: ${stepSpec.shortTitle}`;
        group.add(mesh);
        materials.push(material);
    }
    return { root: group, materials };
}
export class StepPlayer {
    container;
    callbacks;
    renderer;
    scene;
    camera;
    controls;
    floorGroup;
    assemblyRoot;
    rootGuides;
    clock = new THREE.Clock();
    raycaster = new THREE.Raycaster();
    pointer = new THREE.Vector2();
    pointerDownPos = { x: 0, y: 0 };
    doc = null;
    windows = [];
    parts = [];
    groups = new Map();
    totalDuration = 0;
    floorY = -11.45;
    time = 0;
    playing = false;
    loop = true;
    speed = 1.0;
    cameraFollow = true;
    userInteracting = false;
    ghostEnabled = false;
    showGuides = true;
    explodeFactor = 0;
    activeIndex = -1;
    snapshotPaused = false;
    disposed = false;
    rafId = 0;
    camGoalPos = new THREE.Vector3(90, 80, 100);
    camGoalTarget = new THREE.Vector3(0, 0, 0);
    camLerpActive = false;
    constructor(container, callbacks = {}) {
        this.container = container;
        this.callbacks = callbacks;
        this.renderer = new THREE.WebGLRenderer({
            antialias: true,
            alpha: true,
            preserveDrawingBuffer: true,
            powerPreference: 'high-performance',
        });
        this.renderer.setClearColor(0x000000, 0);
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.setSize(container.clientWidth || window.innerWidth, container.clientHeight || window.innerHeight);
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.15;
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;
        this.renderer.shadowMap.enabled = true;
        this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        container.appendChild(this.renderer.domElement);
        this.scene = new THREE.Scene();
        const pmrem = new THREE.PMREMGenerator(this.renderer);
        const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
        this.scene.environment = envTex;
        this.scene.environmentIntensity = 0.88;
        pmrem.dispose();
        const w = container.clientWidth || window.innerWidth;
        const h = container.clientHeight || window.innerHeight;
        this.camera = new THREE.PerspectiveCamera(36, w / h, 0.5, 2500);
        this.camera.position.set(90, 80, 100);
        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.065;
        this.controls.minDistance = 28;
        this.controls.maxDistance = 500;
        this.controls.update();
        this.controls.addEventListener('start', () => {
            this.userInteracting = true;
            this.camLerpActive = false;
        });
        this.controls.addEventListener('end', () => {
            this.userInteracting = false;
        });
        this.setupLights();
        this.floorGroup = new THREE.Group();
        this.scene.add(this.floorGroup);
        this.assemblyRoot = new THREE.Group();
        this.scene.add(this.assemblyRoot);
        this.rootGuides = new THREE.Group();
        this.assemblyRoot.add(this.rootGuides);
        this.bindDomEvents();
        this.animate();
    }
    setupLights() {
        const keyLight = new THREE.DirectionalLight(0xfff5e8, 1.55);
        keyLight.position.set(90, 150, 110);
        keyLight.castShadow = true;
        keyLight.shadow.mapSize.set(2048, 2048);
        keyLight.shadow.camera.near = 20;
        keyLight.shadow.camera.far = 450;
        const d = 120;
        keyLight.shadow.camera.left = -d;
        keyLight.shadow.camera.right = d;
        keyLight.shadow.camera.top = d;
        keyLight.shadow.camera.bottom = -d;
        keyLight.shadow.bias = -0.0005;
        keyLight.shadow.radius = 3;
        this.scene.add(keyLight);
        const fillLight = new THREE.DirectionalLight(0x9ec5ff, 0.7);
        fillLight.position.set(-110, 80, -80);
        this.scene.add(fillLight);
        const underFill = new THREE.DirectionalLight(0xe2e8f0, 0.9);
        underFill.position.set(40, -120, 50);
        this.scene.add(underFill);
        const rimLight = new THREE.DirectionalLight(0xffffff, 0.5);
        rimLight.position.set(10, 75, -140);
        this.scene.add(rimLight);
        this.scene.add(new THREE.AmbientLight(0xdbeafe, 0.24));
    }
    buildFloor(sceneSpec) {
        this.floorGroup.clear();
        this.floorY = sceneSpec.floorY;
        const [fx, fz] = sceneSpec.floorCenter;
        const r = sceneSpec.floorRadius ?? 115;
        const shadowFloor = new THREE.Mesh(new THREE.CircleGeometry(r * 1.26, 72), new THREE.ShadowMaterial({ opacity: 0.34 }));
        shadowFloor.rotation.x = -Math.PI / 2;
        shadowFloor.position.set(fx, this.floorY, fz);
        shadowFloor.receiveShadow = true;
        this.floorGroup.add(shadowFloor);
        const plinth = new THREE.Mesh(new THREE.CylinderGeometry(r, r + 3, 1.2, 72), new THREE.MeshStandardMaterial({
            color: 0x131924,
            roughness: 0.85,
            metalness: 0.15,
            transparent: true,
            opacity: 0.62,
        }));
        plinth.position.set(fx, this.floorY - 0.65, fz);
        plinth.receiveShadow = true;
        this.floorGroup.add(plinth);
        const grid = new THREE.GridHelper(r * 1.9, 22, 0x334155, 0x1e293b);
        grid.position.set(fx, this.floorY + 0.02, fz);
        const gridMat = grid.material;
        gridMat.opacity = 0.38;
        gridMat.transparent = true;
        this.floorGroup.add(grid);
    }
    async load(sopUrl) {
        const resp = await fetch(sopUrl);
        if (!resp.ok) {
            throw new Error(`Failed to fetch SOP document: ${resp.status} ${resp.statusText}`);
        }
        const doc = (await resp.json());
        return this.loadDocument(doc, new URL('.', new URL(sopUrl, window.location.href)).href);
    }
    async loadDocument(doc, baseUrl = './') {
        this.doc = doc;
        this.buildFloor(doc.scene);
        // Build timeline windows
        let cursor = 0;
        this.windows = doc.steps.map((spec, index) => {
            const startT = cursor;
            const endT = cursor + spec.duration;
            cursor = endT;
            return { spec, index, startT, endT };
        });
        this.totalDuration = cursor;
        // Create named sub-assembly groups
        this.groups.clear();
        for (const gSpec of doc.groups ?? []) {
            const node = new THREE.Group();
            node.name = gSpec.id;
            const guidesNode = new THREE.Group();
            node.add(guidesNode);
            this.assemblyRoot.add(node);
            this.groups.set(gSpec.id, {
                id: gSpec.id,
                node,
                guidesNode,
                initialOffset: new THREE.Vector3(...(gSpec.initialOffset ?? [0, 0, 0])),
                moves: [],
            });
        }
        // Compile deterministic chained groupMoves across timeline
        const groupCursors = new Map();
        for (const [id, grp] of this.groups.entries()) {
            groupCursors.set(id, grp.initialOffset.clone());
        }
        for (const w of this.windows) {
            for (const mv of w.spec.groupMoves ?? []) {
                const grp = this.groups.get(mv.group);
                if (!grp)
                    continue;
                const [w0, w1] = mv.window ?? [0, 0.8];
                const dur = w.endT - w.startT;
                const fromVec = groupCursors.get(mv.group).clone();
                const toVec = new THREE.Vector3(...mv.to);
                groupCursors.set(mv.group, toVec.clone());
                let guide = null;
                if (mv.guide) {
                    guide = makeGuideLine(new THREE.Vector3(...mv.guide.from), new THREE.Vector3(...mv.guide.to));
                    this.rootGuides.add(guide);
                }
                grp.moves.push({
                    stepIndex: w.index,
                    startT: w.startT + dur * w0,
                    endT: w.startT + dur * w1,
                    fromVec,
                    toVec,
                    ease: mv.ease ?? 'outCubic',
                    guide,
                    highlight: Boolean(mv.highlight),
                });
            }
        }
        // Load all GLB part meshes in parallel
        const gltfLoader = new GLTFLoader();
        const modelScale = doc.product.modelScale ?? 1000;
        const partWindows = this.windows.filter((w) => Boolean(w.spec.part?.file));
        const totalFiles = partWindows.length;
        let loadedFiles = 0;
        this.parts = await Promise.all(partWindows.map(async (w) => {
            const partSpec = w.spec.part;
            const url = new URL(partSpec.file, baseUrl).href;
            const gltf = await gltfLoader.loadAsync(url);
            const { root, materials } = optimizeGlbScene(gltf.scene, modelScale, w.index, w.spec, partSpec);
            const enterVec = new THREE.Vector3(...partSpec.enterFrom);
            const explodeVec = new THREE.Vector3(...partSpec.explodeOffset);
            const centerVec = new THREE.Vector3(...partSpec.center);
            const guide = makeGuideLine(centerVec.clone().add(enterVec), centerVec.clone());
            const grp = partSpec.group ? this.groups.get(partSpec.group) : undefined;
            if (grp) {
                grp.node.add(root);
                grp.guidesNode.add(guide);
            }
            else {
                this.assemblyRoot.add(root);
                this.rootGuides.add(guide);
            }
            loadedFiles += 1;
            this.callbacks.onProgress?.(loadedFiles, totalFiles, w.spec.shortTitle);
            return {
                stepIndex: w.index,
                startT: w.startT,
                endT: w.endT,
                spec: partSpec,
                groupId: grp ? grp.id : null,
                root,
                materials,
                enterVec,
                explodeVec,
                guide,
            };
        }));
        this.activeIndex = -1;
        this.seek(0, true);
        if (this.windows[0]?.spec.camera) {
            this.snapCamera(this.windows[0].spec.camera);
        }
        this.callbacks.onReady?.(doc, this.totalDuration, this.windows);
        return doc;
    }
    getDocument() {
        return this.doc;
    }
    getWindows() {
        return this.windows;
    }
    getTotalDuration() {
        return this.totalDuration;
    }
    getActiveIndex() {
        return this.activeIndex;
    }
    isPlaying() {
        return this.playing;
    }
    getExplode() {
        return this.explodeFactor;
    }
    isGhostEnabled() {
        return this.ghostEnabled;
    }
    play() {
        if (this.time >= this.totalDuration - 0.05) {
            this.time = 0;
        }
        if (this.explodeFactor > 0.05) {
            this.setExplode(0);
        }
        this.playing = true;
        this.callbacks.onPlayStateChange?.(true);
    }
    pause() {
        this.playing = false;
        this.callbacks.onPlayStateChange?.(false);
    }
    togglePlay() {
        if (this.playing)
            this.pause();
        else
            this.play();
    }
    setLoop(enabled) {
        this.loop = enabled;
    }
    setSpeed(speed) {
        this.speed = speed;
    }
    setCameraFollow(enabled) {
        this.cameraFollow = enabled;
        if (enabled)
            this.resetCamera();
    }
    setGuides(enabled) {
        this.showGuides = enabled;
        this.seek(this.time, false);
    }
    setGhost(enabled) {
        this.ghostEnabled = enabled;
        this.callbacks.onGhostChange?.(enabled);
        this.seek(this.time, false);
    }
    setExplode(val01, autoFrame = false) {
        this.explodeFactor = clamp01(val01);
        this.callbacks.onExplodeChange?.(this.explodeFactor);
        if (this.explodeFactor > 0.05 && this.windows.length > 0) {
            const lastStart = this.windows[this.windows.length - 1].startT;
            if (this.time < lastStart) {
                this.pause();
                this.time = lastStart;
            }
        }
        this.seek(this.time, false);
        if (autoFrame) {
            if (this.explodeFactor > 0.5 && this.doc?.scene.explodeCamera) {
                this.lerpCamera(this.doc.scene.explodeCamera);
            }
            else {
                this.resetCamera();
            }
        }
    }
    jumpToStep(index, autoCamera = true, fraction = 0.02) {
        if (this.windows.length === 0)
            return;
        const clamped = Math.max(0, Math.min(this.windows.length - 1, index));
        const w = this.windows[clamped];
        if (this.explodeFactor > 0 && !w.spec.orbit) {
            this.explodeFactor = 0;
            this.callbacks.onExplodeChange?.(0);
        }
        const targetT = w.startT + (w.endT - w.startT) * clamp01(fraction);
        this.seek(targetT, autoCamera);
    }
    nextStep() {
        this.jumpToStep(this.activeIndex + 1, true, 0.02);
    }
    prevStep() {
        this.jumpToStep(this.activeIndex - 1, true, 0.02);
    }
    restart() {
        this.setExplode(0);
        this.jumpToStep(0, true, 0.0);
        this.play();
    }
    resetCamera() {
        const cur = this.windows[this.activeIndex]?.spec;
        if (cur?.camera) {
            this.lerpCamera(cur.camera);
        }
    }
    lerpCamera(cam) {
        this.camGoalPos.set(...cam.pos);
        this.camGoalTarget.set(...cam.target);
        this.camLerpActive = true;
    }
    snapCamera(cam) {
        this.camera.position.set(...cam.pos);
        this.controls.target.set(...cam.target);
        this.controls.update();
        this.camLerpActive = false;
        this.updateFloorVisibility();
    }
    seek(t, triggerCamera = false) {
        if (this.windows.length === 0)
            return;
        const time = Math.max(0, Math.min(this.totalDuration, t));
        this.time = time;
        let activeIdx = this.windows.length - 1;
        for (let i = 0; i < this.windows.length; i++) {
            if (time < this.windows[i].endT || i === this.windows.length - 1) {
                activeIdx = i;
                break;
            }
        }
        const stepChanged = activeIdx !== this.activeIndex;
        this.activeIndex = activeIdx;
        if (stepChanged) {
            this.callbacks.onStepChange?.(activeIdx, this.windows[activeIdx].spec);
        }
        if ((stepChanged && this.cameraFollow && !this.userInteracting) || triggerCamera) {
            const cam = this.windows[activeIdx].spec.camera;
            if (cam)
                this.lerpCamera(cam);
        }
        const exp = evalEase('inOutCubic', this.explodeFactor);
        // 1. Evaluate all named groups deterministically from their chained groupMoves
        const groupHighlight = new Map();
        for (const grp of this.groups.values()) {
            const pos = grp.initialOffset.clone();
            for (const mv of grp.moves) {
                if (mv.guide)
                    mv.guide.visible = false;
                if (exp >= 0.01)
                    continue;
                if (time >= mv.endT) {
                    pos.copy(mv.toVec);
                }
                else if (time > mv.startT) {
                    const raw = (time - mv.startT) / Math.max(0.0001, mv.endT - mv.startT);
                    const p = evalEase(mv.ease, raw);
                    pos.lerpVectors(mv.fromVec, mv.toVec, p);
                    if (mv.guide && this.showGuides && mv.stepIndex === activeIdx && p > 0.01 && p < 0.96) {
                        mv.guide.visible = true;
                    }
                    if (mv.highlight && mv.stepIndex === activeIdx && p > 0 && p < 0.92) {
                        groupHighlight.set(grp.id, Math.sin(clamp01(p / 0.92) * Math.PI) * 0.09);
                    }
                    break;
                }
                else {
                    break;
                }
            }
            if (exp >= 0.01) {
                pos.set(0, 0, 0);
            }
            grp.node.position.copy(pos);
        }
        // 2. Evaluate all individual part stages
        for (const part of this.parts) {
            const rawProgress = (time - part.startT) / Math.max(0.0001, part.endT - part.startT);
            const visible = part.stepIndex === 0 || rawProgress > 0 || exp > 0.01;
            part.root.visible = visible;
            if (!visible) {
                part.guide.visible = false;
                continue;
            }
            const p = clamp01(rawProgress);
            const moveP = evalEase('outCubic', p / 0.78);
            const fadeP = part.stepIndex === 0 && time < 0.05 ? 1.0 : clamp01(p / 0.18);
            let extraY = 0;
            const bounce = part.spec.snapBounce ?? 0;
            if (bounce > 0 && p > 0.74 && p < 0.94 && exp < 0.01) {
                const sp = (p - 0.74) / 0.2;
                extraY = Math.sin(sp * Math.PI) * bounce;
            }
            const stepOffset = part.enterVec.clone().multiplyScalar(1 - moveP);
            const expOffset = part.explodeVec.clone().multiplyScalar(exp);
            part.root.position.copy(stepOffset).add(expOffset);
            part.root.position.y += extraY;
            part.guide.visible =
                this.showGuides && exp < 0.02 && part.stepIndex === activeIdx && moveP > 0.01 && moveP < 0.96;
            let highlight = 0;
            if (exp < 0.02) {
                if (part.stepIndex === activeIdx && p > 0 && p < 0.85) {
                    highlight = Math.sin(clamp01(p / 0.85) * Math.PI) * 0.15;
                }
                else if (part.groupId && groupHighlight.has(part.groupId)) {
                    highlight = groupHighlight.get(part.groupId);
                }
            }
            for (const mat of part.materials) {
                const wantGhost = this.ghostEnabled && Boolean(part.spec.ghostable);
                const origOpacity = mat.userData.origOpacity ?? 1;
                const origTransparent = Boolean(mat.userData.origTransparent);
                const origDepthWrite = mat.userData.origDepthWrite !== false;
                const targetOpacity = wantGhost ? 0.22 * fadeP : origOpacity * fadeP;
                const needTransparent = wantGhost || fadeP < 0.99 || origTransparent;
                if (mat.transparent !== needTransparent) {
                    mat.transparent = needTransparent;
                    mat.needsUpdate = true;
                }
                mat.opacity = targetOpacity;
                mat.depthWrite = !wantGhost && fadeP >= 0.99 ? origDepthWrite : false;
                if (mat.emissive) {
                    const origEmissive = mat.userData.origEmissive;
                    if (origEmissive)
                        mat.emissive.copy(origEmissive);
                    if (highlight > 0.001) {
                        mat.emissive.r += highlight * 0.25;
                        mat.emissive.g += highlight * 0.55;
                        mat.emissive.b += highlight * 1.0;
                    }
                }
            }
        }
        this.callbacks.onTimeUpdate?.(time, this.totalDuration);
    }
    renderSnapshot() {
        this.snapshotPaused = true;
        this.updateFloorVisibility();
        this.renderer.render(this.scene, this.camera);
    }
    captureDataUrl() {
        return this.renderer.domElement.toDataURL('image/png');
    }
    getDebugSnapshot() {
        const box = new THREE.Box3().setFromObject(this.assemblyRoot);
        const gl = this.renderer.getContext();
        return {
            partsLoaded: this.parts.length,
            stepsTotal: this.windows.length,
            activeIndex: this.activeIndex,
            drawCalls: this.renderer.info.render.calls,
            triangles: this.renderer.info.render.triangles,
            glErr: gl ? gl.getError() : -1,
            boxMin: box.min.toArray(),
            boxMax: box.max.toArray(),
        };
    }
    updateFloorVisibility() {
        this.floorGroup.visible = this.camera.position.y > this.floorY + 3.0;
    }
    bindDomEvents() {
        const el = this.renderer.domElement;
        el.addEventListener('pointerdown', (e) => {
            this.pointerDownPos = { x: e.clientX, y: e.clientY };
        });
        el.addEventListener('pointermove', (e) => {
            if (this.userInteracting || this.parts.length === 0) {
                this.callbacks.onHover?.(null);
                return;
            }
            const hit = this.raycastVisible(e);
            if (hit && hit.object.userData.stageTitle) {
                this.callbacks.onHover?.({
                    title: String(hit.object.userData.stageTitle),
                    stepIndex: Number(hit.object.userData.stageIndex),
                    clientX: e.clientX,
                    clientY: e.clientY,
                });
            }
            else {
                this.callbacks.onHover?.(null);
            }
        });
        el.addEventListener('pointerup', (e) => {
            const moved = Math.hypot(e.clientX - this.pointerDownPos.x, e.clientY - this.pointerDownPos.y);
            if (moved > 5 || this.parts.length === 0)
                return;
            const hit = this.raycastVisible(e);
            if (hit && typeof hit.object.userData.stageIndex === 'number') {
                this.pause();
                this.jumpToStep(hit.object.userData.stageIndex, true, 0.98);
            }
        });
        window.addEventListener('resize', this.handleResize);
    }
    raycastVisible(e) {
        const rect = this.renderer.domElement.getBoundingClientRect();
        this.pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        this.pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
        this.raycaster.setFromCamera(this.pointer, this.camera);
        const roots = this.parts.filter((p) => p.root.visible).map((p) => p.root);
        const hits = this.raycaster.intersectObjects(roots, true);
        return hits.length > 0 ? hits[0] : null;
    }
    handleResize = () => {
        const w = this.container.clientWidth || window.innerWidth;
        const h = this.container.clientHeight || window.innerHeight;
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(w, h);
    };
    animate = () => {
        if (this.disposed || this.snapshotPaused)
            return;
        this.rafId = requestAnimationFrame(this.animate);
        const dt = Math.min(this.clock.getDelta(), 0.05);
        if (this.playing && this.totalDuration > 0) {
            let nextT = this.time + dt * this.speed;
            if (nextT >= this.totalDuration) {
                if (this.loop) {
                    nextT = 0;
                }
                else {
                    nextT = this.totalDuration;
                    this.pause();
                }
            }
            this.seek(nextT, false);
        }
        const activeWin = this.windows[this.activeIndex];
        const orbit = activeWin?.spec.orbit;
        if (orbit && this.playing && this.cameraFollow && !this.userInteracting) {
            this.camLerpActive = false;
            const p = clamp01((this.time - activeWin.startT) / Math.max(0.0001, activeWin.endT - activeWin.startT));
            const angle = (orbit.startAngle ?? 0.72) + p * Math.PI * 2.0 * (orbit.turns ?? 1);
            const [cx, cy, cz] = orbit.center;
            const bob = orbit.bob ?? 16;
            this.camera.position.set(cx + Math.sin(angle) * orbit.radius, orbit.height + Math.sin(p * Math.PI * 2) * bob, cz + Math.cos(angle) * orbit.radius);
            this.controls.target.lerp(new THREE.Vector3(cx, cy, cz), 0.08);
        }
        else if (this.camLerpActive && !this.userInteracting) {
            this.camera.position.lerp(this.camGoalPos, 1 - Math.exp(-4.5 * dt));
            this.controls.target.lerp(this.camGoalTarget, 1 - Math.exp(-4.5 * dt));
            if (this.camera.position.distanceTo(this.camGoalPos) < 0.25 &&
                this.controls.target.distanceTo(this.camGoalTarget) < 0.25) {
                this.camLerpActive = false;
            }
        }
        this.controls.update();
        this.updateFloorVisibility();
        this.renderer.render(this.scene, this.camera);
    };
    dispose() {
        this.disposed = true;
        cancelAnimationFrame(this.rafId);
        window.removeEventListener('resize', this.handleResize);
        this.controls.dispose();
        this.renderer.dispose();
    }
}
