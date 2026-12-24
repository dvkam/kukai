import { TestBed } from '@angular/core/testing';
import { KukaiService } from './kukai.service';
import { SubjectService, KUKAI_SERVICE_DISCOVER_KEY, KUKAI_SERVICE_EXPLORE_KEY } from '../subject/subject.service';

const EXPLORE_FETCHED_AT_KEY = 'kukai-service-explore-fetched-at';
const DISCOVER_FETCHED_AT_KEY = 'kukai-service-discover-fetched-at';

function exploreBody(signature = 'explore-v1') {
  const environment = {
    blockList: ['blocked-contract'],
    contractAliases: [],
    model3DAllowList: ['model-contract']
  };
  return {
    data: {
      environment: {
        mainnet: environment,
        ghostnet: environment
      }
    },
    signature
  };
}

function discoverBody(signature = 'discover-v1', items = undefined) {
  return {
    data: [
      {
        title: 'All',
        items: items ?? [
          {
            title: 'Example app',
            categories: ['DeFi'],
            squareLogoUri: 'https://example.com/logo.png',
            wideLogoUri: 'https://example.com/wide.png',
            webBannerUri: 'https://example.com/banner.png',
            mobileBannerUri: 'https://example.com/mobile.png',
            projectUrl: 'https://example.com',
            description: 'Example discover item'
          }
        ]
      }
    ],
    signature
  };
}

describe('KukaiService', () => {
  let service: KukaiService;
  let subjectService: SubjectService;

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [SubjectService]
    });
  });

  afterEach(() => {
    localStorage.clear();
  });

  function injectServices(): void {
    subjectService = TestBed.inject(SubjectService);
    service = TestBed.inject(KukaiService);
  }

  it('should be created', () => {
    injectServices();
    expect(service).toBeTruthy();
  });

  it('fetches and stores explore data when no fresh cache exists', async () => {
    injectServices();
    const blocklistNext = spyOn(subjectService.blocklist, 'next');
    const contractAliasesNext = spyOn(subjectService.contractAliases, 'next');
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(Response.json(exploreBody()));

    await service.fetchExploreData();

    expect(fetchSpy).toHaveBeenCalledOnceWith('https://services.kukai.app/v2/explore', { method: 'GET', signal: jasmine.any(AbortSignal) });
    expect(service.explore?.signature).toBe('explore-v1');
    expect(service.model3dAllowList).toEqual(['model-contract']);
    expect(blocklistNext).toHaveBeenCalledWith(['blocked-contract']);
    expect(contractAliasesNext).toHaveBeenCalledWith([]);
    expect(localStorage.getItem(KUKAI_SERVICE_EXPLORE_KEY)).toContain('explore-v1');
    expect(Number(localStorage.getItem(EXPLORE_FETCHED_AT_KEY))).toBeGreaterThan(0);
  });

  it('skips explore network refresh while the cached response is fresh', async () => {
    localStorage.setItem(KUKAI_SERVICE_EXPLORE_KEY, JSON.stringify(exploreBody()));
    localStorage.setItem(EXPLORE_FETCHED_AT_KEY, String(Date.now()));
    injectServices();
    const fetchSpy = spyOn(window, 'fetch');

    await service.fetchExploreData();

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(service.explore?.signature).toBe('explore-v1');
  });

  it('refreshes the blocklist at every five-minute poll', async () => {
    localStorage.setItem(KUKAI_SERVICE_EXPLORE_KEY, JSON.stringify(exploreBody()));
    // The last answer arrived shortly after the previous poll.
    localStorage.setItem(EXPLORE_FETCHED_AT_KEY, String(Date.now() - 5 * 60 * 1000 + 5000));
    injectServices();
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(Response.json(exploreBody('explore-v2')));

    await service.fetchExploreData();

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(service.explore?.signature).toBe('explore-v2');
  });

  it('deduplicates concurrent explore refreshes', async () => {
    injectServices();
    let resolveFetch: (response: Response) => void;
    const pendingFetch = new Promise<Response>((resolve) => {
      resolveFetch = resolve;
    });
    const fetchSpy = spyOn(window, 'fetch').and.returnValue(pendingFetch);

    const first = service.fetchExploreData();
    const second = service.fetchExploreData();
    resolveFetch(Response.json(exploreBody()));
    await Promise.all([first, second]);

    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('does not overwrite a signed explore cache or suppress retries for an unsigned response', async () => {
    localStorage.setItem(KUKAI_SERVICE_EXPLORE_KEY, JSON.stringify(exploreBody()));
    localStorage.setItem(EXPLORE_FETCHED_AT_KEY, '0');
    injectServices();
    spyOn(console, 'error');
    const unsigned = exploreBody('explore-v2') as any;
    delete unsigned.signature;
    spyOn(window, 'fetch').and.resolveTo(Response.json(unsigned));

    await service.fetchExploreData();

    expect(service.explore?.signature).toBe('explore-v1');
    expect(localStorage.getItem(KUKAI_SERVICE_EXPLORE_KEY)).toContain('explore-v1');
    expect(localStorage.getItem(EXPLORE_FETCHED_AT_KEY)).toBe('0');
  });

  it('gives up on a stalled request so that the next refresh can run', async () => {
    jasmine.clock().install();
    try {
      injectServices();
      spyOn(console, 'error');
      const stalled = (_url: any, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => init?.signal?.addEventListener('abort', () => reject(new Error('aborted'))));
      const fetchSpy = spyOn(window, 'fetch').and.callFake(stalled);
      const refreshes = [service.fetchExploreData(), service.fetchDiscoverItems()];
      jasmine.clock().tick(30000);
      let settled = false;
      Promise.all(refreshes).then(() => (settled = true));
      for (let i = 0; i < 20; i++) await Promise.resolve();
      expect(settled).toBeTrue();

      fetchSpy.and.callFake((url: any) => Promise.resolve(Response.json(String(url).includes('explore') ? exploreBody() : discoverBody())));
      await Promise.all([service.fetchExploreData(), service.fetchDiscoverItems()]);
      expect(service.explore?.signature).toBe('explore-v1');
      expect(service.discover?.signature).toBe('discover-v1');
    } finally {
      jasmine.clock().uninstall();
    }
  });

  it('does not mark explore fresh after an HTTP failure', async () => {
    injectServices();
    spyOn(console, 'error');
    spyOn(window, 'fetch').and.resolveTo(new Response('error', { status: 503 }));

    await service.fetchExploreData();

    expect(localStorage.getItem(EXPLORE_FETCHED_AT_KEY)).toBeNull();
  });

  it('skips discover network refresh while the cached response is fresh', async () => {
    localStorage.setItem(KUKAI_SERVICE_DISCOVER_KEY, JSON.stringify(discoverBody()));
    localStorage.setItem(DISCOVER_FETCHED_AT_KEY, String(Date.now()));
    injectServices();
    const fetchSpy = spyOn(window, 'fetch');

    await service.fetchDiscoverItems();

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(service.discover?.signature).toBe('discover-v1');
  });

  it('fetches, stores, and emits discover items on demand', async () => {
    injectServices();
    const discoverNext = spyOn(subjectService.discoverItems, 'next');
    const fetchSpy = spyOn(window, 'fetch').and.resolveTo(Response.json(discoverBody()));

    await service.fetchDiscoverItems();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(fetchSpy).toHaveBeenCalledOnceWith('https://services.ghostnet.kukai.app/v4/discover?all=true', { method: 'GET', signal: jasmine.any(AbortSignal) });
    expect(service.discover?.signature).toBe('discover-v1');
    expect(localStorage.getItem(KUKAI_SERVICE_DISCOVER_KEY)).toContain('discover-v1');
    expect(Number(localStorage.getItem(DISCOVER_FETCHED_AT_KEY))).toBeGreaterThan(0);
    expect(discoverNext).toHaveBeenCalledTimes(1);
    expect(discoverNext.calls.mostRecent().args[0][0].title).toBe('Example app');
  });

  it('publishes an empty Discover catalog over a stale cached catalog', async () => {
    localStorage.setItem(KUKAI_SERVICE_DISCOVER_KEY, JSON.stringify(discoverBody()));
    localStorage.setItem(DISCOVER_FETCHED_AT_KEY, '0');
    injectServices();
    const discoverNext = spyOn(subjectService.discoverItems, 'next');
    spyOn(window, 'fetch').and.resolveTo(Response.json(discoverBody('discover-empty', [])));

    await service.fetchDiscoverItems();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(service.discover?.signature).toBe('discover-empty');
    expect(localStorage.getItem(KUKAI_SERVICE_DISCOVER_KEY)).toContain('discover-empty');
    expect(discoverNext).toHaveBeenCalledWith([]);
  });

  it('updates discover freshness without republishing an unchanged signature', async () => {
    localStorage.setItem(KUKAI_SERVICE_DISCOVER_KEY, JSON.stringify(discoverBody()));
    localStorage.setItem(DISCOVER_FETCHED_AT_KEY, '0');
    injectServices();
    const discoverNext = spyOn(subjectService.discoverItems, 'next');
    spyOn(window, 'fetch').and.resolveTo(Response.json(discoverBody()));

    await service.fetchDiscoverItems();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(discoverNext).not.toHaveBeenCalled();
    expect(Number(localStorage.getItem(DISCOVER_FETCHED_AT_KEY))).toBeGreaterThan(0);
  });

  it('does not mark an unsigned discover response fresh on an empty cache', async () => {
    injectServices();
    spyOn(console, 'error');
    const unsigned = discoverBody() as any;
    delete unsigned.signature;
    spyOn(window, 'fetch').and.resolveTo(Response.json(unsigned));

    await service.fetchDiscoverItems();

    expect(service.discover).toBeUndefined();
    expect(localStorage.getItem(DISCOVER_FETCHED_AT_KEY)).toBeNull();
  });

  it('does not mark discover fresh after a malformed response', async () => {
    injectServices();
    spyOn(console, 'error');
    spyOn(window, 'fetch').and.resolveTo(Response.json({ data: [], signature: 'malformed' }));

    await service.fetchDiscoverItems();

    expect(localStorage.getItem(DISCOVER_FETCHED_AT_KEY)).toBeNull();
    expect(service.discover).toBeUndefined();
  });
});
