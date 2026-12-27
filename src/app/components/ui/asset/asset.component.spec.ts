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

  it('uses non-audio image metadata to skip an audio-only probe', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch');

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: 'image/jpeg' });

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(component.mimeType).toBe('image/jpeg');
  });

  it('uses non-audio video metadata to skip an audio-only probe', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch');

    await component.determineMime({ uri: 'https://example.test/asset.mp4', mimeType: 'video/mp4' });

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(component.mimeType).toBe('video/mp4');
  });

  it('does not use image metadata to skip the probe for normal rendering', async () => {
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'image/webp' } }));

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: 'image/jpeg' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('image/webp');
  });

  it('probes gif metadata in the audio-only detector', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'image/webp' } }));

    await component.determineMime({ uri: 'https://example.test/asset.gif', mimeType: 'image/gif' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('image/webp');
  });

  it('probes audio metadata in the audio-only detector because the exact type is needed', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'audio/mpeg' } }));

    await component.determineMime({ uri: 'https://example.test/asset.audio', mimeType: 'audio/wav' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('audio/mpeg');
  });

  it('probes ambiguous application container metadata in the audio-only detector', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'audio/ogg' } }));

    await component.determineMime({ uri: 'https://example.test/asset', mimeType: 'application/x-ogg' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('audio/ogg');
  });

  it('uses a one-byte range probe in the audio-only detector', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'video/mp4' } }));

    await component.determineMime({ uri: 'https://example.test/asset', mimeType: 'unknown' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect((fetchSpy.calls.mostRecent().args[1]?.headers as any)?.Range).toBe('bytes=0-0');
  });

  it('does not use a range probe for normal rendering', async () => {
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'image/webp' } }));

    await component.determineMime({ uri: 'https://example.test/asset', mimeType: 'unknown' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect((fetchSpy.calls.mostRecent().args[1]?.headers as any)?.Range).toBeUndefined();
  });

  it('uses a range probe when metadata already indicates audio', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'audio/mpeg' } }));

    await component.determineMime({ uri: 'https://example.test/asset.audio', mimeType: ' AUDIO/WAV; charset=utf-8' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect((fetchSpy.calls.mostRecent().args[1]?.headers as any)?.Range).toBe('bytes=0-0');
  });

  it('falls back to a full probe when a range probe is rejected', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.callFake((_input: any, init: any) => {
      if (init?.headers?.Range) {
        return Promise.reject(new TypeError('CORS preflight failed'));
      }
      return Promise.resolve(new Response('asset', { headers: { 'content-type': 'audio/mpeg' } }));
    });

    await component.determineMime({ uri: 'https://example.test/asset.audio', mimeType: 'unknown' });

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect((fetchSpy.calls.argsFor(0)[1]?.headers as any)?.Range).toBe('bytes=0-0');
    expect((fetchSpy.calls.argsFor(1)[1]?.headers as any)?.Range).toBeUndefined();
    expect(component.mimeType).toBe('audio/mpeg');
  });

  it('falls back to a full probe when a range probe is not OK', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.callFake((_input: any, init: any) => {
      if (init?.headers?.Range) {
        return Promise.resolve(new Response('range error', { status: 416 }));
      }
      return Promise.resolve(new Response('asset', { headers: { 'content-type': 'audio/mpeg' } }));
    });

    await component.determineMime({ uri: 'https://example.test/asset.audio', mimeType: 'unknown' });

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect((fetchSpy.calls.argsFor(0)[1]?.headers as any)?.Range).toBe('bytes=0-0');
    expect((fetchSpy.calls.argsFor(1)[1]?.headers as any)?.Range).toBeUndefined();
    expect(component.mimeType).toBe('audio/mpeg');
  });

  it('caps total retries when range and full probes fail', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.callFake(() => Promise.resolve(new Response('error', { status: 500 })));

    await expectAsync(component.determineMime({ uri: 'https://example.test/asset', mimeType: 'unknown' })).toBeRejectedWithError('Failed to fetch asset');

    expect(fetchSpy).toHaveBeenCalledTimes(3);
    expect((fetchSpy.calls.argsFor(0)[1]?.headers as any)?.Range).toBe('bytes=0-0');
    expect((fetchSpy.calls.argsFor(1)[1]?.headers as any)?.Range).toBeUndefined();
    expect((fetchSpy.calls.argsFor(2)[1]?.headers as any)?.Range).toBeUndefined();
  });

  it('does not cancel the body when an audio-only range probe finds audio', async () => {
    component.requires = ['audio'];
    const response = new Response('asset', { headers: { 'content-type': 'audio/mpeg' } });
    const cancelSpy = spyOn(response.body, 'cancel').and.returnValue(Promise.resolve());
    spyOn(window, 'fetch').and.resolveTo(response);

    await component.determineMime({ uri: 'https://example.test/asset.audio', mimeType: 'unknown' });

    expect(cancelSpy).not.toHaveBeenCalled();
  });

  it('probes unknown metadata in the audio-only detector', async () => {
    component.requires = ['audio'];
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': 'image/webp' } }));

    await component.determineMime({ uri: 'https://example.test/asset', mimeType: 'unknown' });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(component.mimeType).toBe('image/webp');
  });

  it('cancels the unused body when an audio-only probe finds non-audio media', async () => {
    component.requires = ['audio'];
    const response = new Response('asset', { headers: { 'content-type': 'video/mp4' } });
    const cancelSpy = spyOn(response.body, 'cancel').and.returnValue(Promise.resolve());
    spyOn(window, 'fetch').and.resolveTo(response);

    await component.determineMime({ uri: 'https://example.test/asset.mp4', mimeType: 'unknown' });

    expect(cancelSpy).toHaveBeenCalledTimes(1);
  });

  it('does not cancel the response body when the probed media will render', async () => {
    const response = new Response('asset', { headers: { 'content-type': 'image/webp' } });
    const cancelSpy = spyOn(response.body, 'cancel').and.returnValue(Promise.resolve());
    spyOn(window, 'fetch').and.resolveTo(response);

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: '' });

    expect(cancelSpy).not.toHaveBeenCalled();
  });

  it('normalizes parameterized and mixed-case probe MIME types', async () => {
    spyOn(window, 'fetch').and.resolveTo(new Response('asset', { headers: { 'content-type': ' Image/WEBP; charset=utf-8' } }));

    await component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: '' });

    expect(component.mimeType).toBe('image/webp');
  });

  it('retries failed MIME probes before throwing', async () => {
    let attempts = 0;
    spyOn(window, 'fetch').and.callFake(() => {
      attempts++;
      return Promise.resolve(new Response(null, { status: 500 }));
    });

    await expectAsync(component.determineMime({ uri: 'https://example.test/asset.webp', mimeType: '' })).toBeRejectedWithError('Failed to fetch asset');

    expect(attempts).toBe(3);
  });
});
