import { Injectable } from '@angular/core';
import { BehaviorSubject } from 'rxjs/internal/BehaviorSubject';
import { CONSTANTS } from '../../../environments/environment';
import { SubjectService, KUKAI_SERVICE_EXPLORE_KEY, KUKAI_SERVICE_DISCOVER_KEY } from '../subject/subject.service';

export interface ContractAlias {
  name: string;
  contractAddresses: string[];
  description?: string;
  thumbnailImageUrl: string;
  discover?: {
    dappUrl: string;
    category: string[];
    discoverImageUrl: string;
    hasZoomDiscoverImage: string;
  };
}

export interface ExploreData {
  blockList: string[];
  model3DAllowList: string[];
  contractAliases: ContractAlias[];
}

interface ExploreResponse {
  data: {
    environment: {
      mainnet: ExploreData;
      ghostnet: ExploreData;
    };
  };
  signature: string;
}

export interface DiscoverItem {
  title: string;
  categories: string[];
  squareLogoUri: string;
  wideLogoUri: string;
  webBannerUri: string;
  mobileBannerUri: string;
  projectUrl: string;
  description: string;
  backgroundColor?: string;
  zoomDiscoverImg?: boolean;
}

interface Discover {
  data: DiscoverCategory[];
  signature: string;
}
interface DiscoverCategory {
  title: string;
  items: DiscoverItem[];
}

const EXPLORE_FETCHED_AT_KEY = 'kukai-service-explore-fetched-at';
const DISCOVER_FETCHED_AT_KEY = 'kukai-service-discover-fetched-at';

@Injectable({
  providedIn: 'root'
})
export class KukaiService {
  // Explore carries the scam blocklist: well below the five-minute poll, so that no poll is skipped.
  private readonly exploreRefreshMs = 60 * 1000;
  private readonly discoverRefreshMs = 60 * 60 * 1000;
  private readonly requestTimeoutMs = 30000;
  private exploreFetchedAt = 0;
  private discoverFetchedAt = 0;
  private exploreFetch: Promise<void> | null = null;
  private discoverFetch: Promise<void> | null = null;
  model3dAllowList: string[];
  explore: ExploreResponse = undefined;
  discover: Discover = undefined;
  constructor(public subjectService: SubjectService) {
    try {
      const explore = JSON.parse(localStorage.getItem(KUKAI_SERVICE_EXPLORE_KEY));
      const env = CONSTANTS.MAINNET ? explore.data.environment.mainnet : explore.data.environment.ghostnet;
      env.blockList && env.contractAliases;
      this.explore = explore;
      this.model3dAllowList = env.model3DAllowList;
      this.exploreFetchedAt = this.readFetchedAt(EXPLORE_FETCHED_AT_KEY);
    } catch (e) {
      this.explore = undefined;
      this.model3dAllowList = [];
    }
    try {
      const discover = JSON.parse(localStorage.getItem(KUKAI_SERVICE_DISCOVER_KEY));
      discover.data.length;
      const all = discover.data.find((e) => e?.title === 'All').items;
      all.length;
      this.discover = discover;
      this.discoverFetchedAt = this.readFetchedAt(DISCOVER_FETCHED_AT_KEY);
    } catch (e) {
      this.discover = undefined;
    }
  }
  async fetchExploreData(force = false): Promise<void> {
    if (!force && this.isFresh(this.exploreFetchedAt, this.exploreRefreshMs)) {
      return;
    }
    if (this.exploreFetch) {
      return this.exploreFetch;
    }
    const request = this.updateExploreData();
    this.exploreFetch = request;
    try {
      await request;
    } finally {
      if (this.exploreFetch === request) {
        this.exploreFetch = null;
      }
    }
  }

  private async updateExploreData(): Promise<void> {
    try {
      const explore: ExploreResponse = await this.fetchJson('https://services.kukai.app/v2/explore');
      const { data, signature } = explore;
      const env = CONSTANTS.MAINNET ? data.environment.mainnet : data.environment.ghostnet;
      if (typeof signature !== 'string' || !signature.length || !Array.isArray(env?.blockList) || !Array.isArray(env?.contractAliases)) {
        throw new Error('Malformed explore response');
      }
      if (signature !== this.explore?.signature) {
        console.log('Explore change detected');
        this.explore = explore;
        this.subjectService.blocklist.next(env.blockList);
        this.subjectService.contractAliases.next(env.contractAliases);
        this.model3dAllowList = env.model3DAllowList;
        localStorage.setItem(KUKAI_SERVICE_EXPLORE_KEY, JSON.stringify(explore));
      }
      this.markExploreFetched();
    } catch (error) {
      console.error(error);
    }
  }

  async fetchDiscoverItems(force = false): Promise<void> {
    if (!force && this.isFresh(this.discoverFetchedAt, this.discoverRefreshMs)) {
      return;
    }
    if (this.discoverFetch) {
      return this.discoverFetch;
    }
    const request = this.updateDiscoverItems();
    this.discoverFetch = request;
    try {
      await request;
    } finally {
      if (this.discoverFetch === request) {
        this.discoverFetch = null;
      }
    }
  }

  private async updateDiscoverItems(): Promise<void> {
    let network = CONSTANTS.MAINNET ? '' : 'ghostnet.';
    try {
      const discover: Discover = await this.fetchJson(`https://services.${network}kukai.app/v4/discover?all=true`);
      const { data, signature } = discover;
      const all = data?.find((category) => category.title === 'All');
      if (typeof signature !== 'string' || !signature.length || !Array.isArray(all?.items)) {
        throw new Error('Malformed discover response');
      }
      if (signature !== this.discover?.signature) {
        console.log('Discover change detected');
        this.discover = discover;
        localStorage.setItem(KUKAI_SERVICE_DISCOVER_KEY, JSON.stringify(discover));
        setTimeout(() => {
          this.subjectService.discoverItems.next(all.items);
        }, 0);
      }
      this.markDiscoverFetched();
    } catch (error) {
      console.error(error);
    }
  }

  // Later refreshes wait for the one in flight, so a request that never ends would stop all of them.
  private async fetchJson(url: string): Promise<any> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), this.requestTimeoutMs);
    try {
      const response = await fetch(url, { method: 'GET', signal: controller.signal });
      if (!response.ok) {
        throw new Error(`HTTP error! Status: ${response.status}`);
      }
      return await response.json();
    } finally {
      clearTimeout(timeout);
    }
  }

  private readFetchedAt(key: string): number {
    const fetchedAt = Number(localStorage.getItem(key));
    return Number.isFinite(fetchedAt) ? fetchedAt : 0;
  }

  private isFresh(fetchedAt: number, maxAgeMs: number): boolean {
    const age = Date.now() - fetchedAt;
    return age >= 0 && age < maxAgeMs;
  }

  private markExploreFetched(): void {
    this.exploreFetchedAt = Date.now();
    localStorage.setItem(EXPLORE_FETCHED_AT_KEY, String(this.exploreFetchedAt));
  }

  private markDiscoverFetched(): void {
    this.discoverFetchedAt = Date.now();
    localStorage.setItem(DISCOVER_FETCHED_AT_KEY, String(this.discoverFetchedAt));
  }
}
