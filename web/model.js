// Copyright (C) 2026 Reagen Ward
// SPDX-License-Identifier: GPL-2.0-or-later

// The 3D view's drawing (PRD FR-29): the frame's STL, drawn with three.js, which is vendored
// at a pinned version in vendor/three/ (see its VERSION). index.html's import map resolves
// "three" there. app.js loads this module when the 3D tab first opens, and decides what to
// show; this module only draws.

import {
  Color, DirectionalLight, HemisphereLight, Mesh, MeshStandardMaterial, PerspectiveCamera,
  Scene, Vector3, WebGLRenderer,
} from 'three';
import {OrbitControls} from './vendor/three/OrbitControls.js';
import {STLLoader} from './vendor/three/STLLoader.js';

// The model's axes are the PRD's (5.1): x forward, y the rider's left, z up. The first view
// looks from the drive side (the rider's right), a little ahead and above.
const UP = new Vector3(0, 0, 1);
const LOOK_FROM = new Vector3(0.5, -1, 0.4).normalize();
const FOV_DEG = 30;
const MARGIN = 1.1;  // room around the model when it is framed
const BACKGROUND = 0xffffff;
const STEEL = 0xa7b4bf;

const MAX_PIXEL_RATIO = 2;  // sharper than this costs more than it shows

// Whether the browser gives WebGL 2, which three.js needs (FR-29). app.js asks before it asks
// for any STL for the view.
export function hasWebGL2() {
  return document.createElement('canvas').getContext('webgl2') !== null;
}

// One 3D view in `host`: a canvas that fills it. Drag turns the model, the wheel or a pinch
// zooms, a right-drag pans (three.js's orbit controls). fit() frames the whole model again.
// Like the drawings, a view the user chose is kept when a new model comes; until then each
// model is framed. Drawing happens on demand: when something changes, not in a loop. A lost
// WebGL context is drawn again when the browser restores it (FR-29); three.js rebuilds its
// own state first, from its own listener.
export class ModelView {
  constructor(host) {
    this.host = host;
    this.renderer = new WebGLRenderer({antialias: true});
    host.append(this.renderer.domElement);
    this.renderer.domElement.addEventListener('webglcontextrestored', () => this.draw());
    this.scene = new Scene();
    this.scene.background = new Color(BACKGROUND);
    const sky = new HemisphereLight(0xffffff, 0x6f7a82, 1.2);
    sky.position.copy(UP);
    this.scene.add(sky);
    this.camera = new PerspectiveCamera(FOV_DEG, 1, 1, 10_000);
    this.camera.up.copy(UP);
    // A light from over the viewer's right shoulder, which turns with the camera.
    const key = new DirectionalLight(0xffffff, 2.8);
    key.position.set(1, 2, 1);  // in the camera's frame: right, up, behind the viewer
    key.target = this.camera;
    this.camera.add(key);
    this.scene.add(this.camera);
    this.material = new MeshStandardMaterial({color: STEEL, metalness: 0.1, roughness: 0.5});
    this.mesh = null;
    this.chosen = false;  // the user has turned, zoomed or panned since the last reset
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.addEventListener('start', () => { this.chosen = true; });
    this.controls.addEventListener('change', () => this.draw());
    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
  }

  // Show an STL (bytes, binary or ASCII); returns its triangle count. An STL that cannot be
  // read, or holds no triangles, throws, and the model shown stays.
  show(bytes) {
    const data = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    const geometry = new STLLoader().parse(data);
    const triangles = geometry.getAttribute('position').count / 3;
    if (!(triangles > 0)) {
      geometry.dispose();
      throw new Error('The STL from the engine has no triangles in it.');
    }
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();
    if (this.mesh) {
      this.scene.remove(this.mesh);
      this.mesh.geometry.dispose();
    }
    this.mesh = new Mesh(geometry, this.material);
    this.scene.add(this.mesh);
    if (this.chosen) this.draw();
    else this.fit();
    return triangles;
  }

  // Frame the whole model, seen from LOOK_FROM: the camera looks at the middle of its box,
  // from just far enough away that every vertex is in view, with MARGIN to spare.
  fit() {
    this.chosen = false;
    if (!this.mesh) return;
    const {geometry} = this.mesh;
    const center = geometry.boundingBox.getCenter(new Vector3());
    // The camera's axes, as three.js's lookAt makes them: back (towards the camera), right, up.
    const back = LOOK_FROM;
    const right = new Vector3().crossVectors(UP, back).normalize();
    const up = new Vector3().crossVectors(back, right);
    const tanUp = Math.tan((FOV_DEG * Math.PI) / 360) / MARGIN;
    const tanRight = tanUp * this.camera.aspect;
    const position = geometry.getAttribute('position');
    const v = new Vector3();
    let distance = 0;
    for (let i = 0; i < position.count; i++) {
      v.fromBufferAttribute(position, i).sub(center);
      const toward = v.dot(back);
      distance = Math.max(distance, toward + Math.abs(v.dot(right)) / tanRight,
                          toward + Math.abs(v.dot(up)) / tanUp);
    }
    const {radius} = geometry.boundingSphere;
    this.controls.maxDistance = distance * 10;
    // Far enough that the whole model shows even zoomed out as far as the controls allow.
    this.camera.near = radius / 100;
    this.camera.far = this.controls.maxDistance + 2 * radius;
    this.camera.updateProjectionMatrix();
    this.camera.position.copy(center).addScaledVector(LOOK_FROM, distance);
    this.controls.target.copy(center);
    this.controls.update();
    this.draw();
  }

  resize() {
    const {clientWidth: width, clientHeight: height} = this.host;
    if (!width || !height) return;  // the tab is hidden
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, MAX_PIXEL_RATIO));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    if (this.chosen) this.draw();
    else this.fit();
  }

  draw() {
    if (this.host.clientWidth && this.host.clientHeight) {
      this.renderer.render(this.scene, this.camera);
    }
  }
}
