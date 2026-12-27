import { ElementRef } from '@angular/core';
import { AppComponent } from '../../../app.component';
import { AssetComponent } from './asset.component';

describe('3D collectible renderer', () => {
  let component: AssetComponent;
  let webgl: boolean;

  beforeEach(() => {
    webgl = AppComponent.hasWebGL;
    component = new AssetComponent(new ElementRef(document.createElement('div')), null, null);
  });

  afterEach(() => (AppComponent.hasWebGL = webgl));

  it('keeps a model on the fallback path when WebGL is unavailable', () => {
    AppComponent.hasWebGL = false;
    component.mimeType = 'model/gltf-binary';
    component.setSrc({ uri: 'https://example.test/collectible.glb' });
    expect(component.display).toBe(component.Display.image);
    expect(component.preSrc).toBe(component.unknownUrl);
  });

  it('registers the viewer on demand for a model and keeps its controls available', async () => {
    AppComponent.hasWebGL = true;
    component.mimeType = 'model/gltf-binary';
    component.updateDisplay();
    await customElements.whenDefined('model-viewer');
    expect(component.display).toBe(component.Display.threeD);
    const viewer = document.createElement('model-viewer');
    expect('cameraControls' in viewer).toBeTrue();
    expect('ar' in viewer).toBeTrue();
  });

  it('uses image metadata without a MIME probe', async () => {
    const fetchSpy = spyOn(window, 'fetch');

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: 'image/jpeg' });

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(component.mimeType).toBe('image/jpeg');
  });

  it('uses application metadata without a MIME probe', async () => {
    const fetchSpy = spyOn(window, 'fetch');

    await component.determineMime({ uri: 'https://example.test/asset', mimeType: 'application/pdf' });

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(component.mimeType).toBe('application/pdf');
  });

  it('probes gif metadata because the proxy can transform it', async () => {
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'image/webp' } }));

    await component.determineMime({ uri: 'https://example.test/asset.gif', mimeType: 'image/gif' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('image/webp');
  });

  it('probes video metadata because media elements need the exact type', async () => {
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'video/mp4' } }));

    await component.determineMime({ uri: 'https://example.test/asset.mp4', mimeType: 'video/webm' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('video/mp4');
  });

  it('aborts the MIME probe after response headers arrive', async () => {
    const signals: AbortSignal[] = [];
    spyOn(window, 'fetch').and.callFake((_input: any, init: any) => {
      signals.push(init?.signal);
      return Promise.resolve(new Response('asset', { headers: { 'content-type': 'image/webp' } }));
    });

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: '' });

    expect(signals.length).toBe(1);
    expect(signals[0].aborted).toBeTrue();
    expect(component.mimeType).toBe('image/webp');
  });

  it('aborts every retrying MIME probe after response headers arrive', async () => {
    const signals: AbortSignal[] = [];
    let attempts = 0;
    spyOn(window, 'fetch').and.callFake((_input: any, init: any) => {
      signals.push(init?.signal);
      attempts++;
      return Promise.resolve(new Response(null, { status: attempts === 1 ? 500 : 200, headers: { 'content-type': 'image/webp' } }));
    });

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: '' });

    expect(signals.length).toBe(2);
    expect(signals.every((signal) => signal.aborted)).toBeTrue();
  });
});
