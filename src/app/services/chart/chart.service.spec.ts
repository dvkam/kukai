import { TestBed } from '@angular/core/testing';

import { ChartService } from './chart.service';
import { ChartSeries } from '../../components/ui/chart/chart.component';

describe('ChartService', () => {
  let service: ChartService;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    service = TestBed.inject(ChartService);
  });

  function mockGraphQlResponses(statsRows: any[] = [{ tvlUsd: 1 }]) {
    const queries: string[] = [];
    const fetchSpy = spyOn(window, 'fetch').and.callFake((_input: any, init?: any) => {
      const query = JSON.parse(init.body).query;
      queries.push(query);
      const table = query.includes('stats1d') ? 'stats1d' : query.includes('quotes1d') ? 'quotes1d' : 'quotes1h';
      const rows = table === 'stats1d' ? statsRows : [{ close: '1' }];
      return Promise.resolve(Response.json({ data: { [table]: rows } }));
    });
    return { fetchSpy, queries };
  }

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('uses bounded ordered quote queries for every chart series', async () => {
    const { fetchSpy, queries } = mockGraphQlResponses();
    const expectedLimits = {
      [ChartSeries.day]: 25,
      [ChartSeries.week]: 168,
      [ChartSeries.month]: 32,
      [ChartSeries.year]: 365
    };

    for (const series of [ChartSeries.day, ChartSeries.week, ChartSeries.month, ChartSeries.year]) {
      await service.fetchHistoricalQuotesByContract('KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn_0', series);
    }

    expect(fetchSpy).toHaveBeenCalledTimes(4);
    for (const series of [ChartSeries.day, ChartSeries.week, ChartSeries.month, ChartSeries.year]) {
      const query = queries[Object.values(ChartSeries).indexOf(series)];
      expect(query).toContain('order_by: {bucket: desc}');
      expect(query).toContain(`limit: ${expectedLimits[series]}`);
      expect(query).toContain(series === ChartSeries.month || series === ChartSeries.year ? 'quotes1d' : 'quotes1h');
    }
  });

  it('requests only the stats field consumed by the chart', async () => {
    const { queries } = mockGraphQlResponses();

    await service.fetchHistoricalStatsByContract('KT1TxqZ8QtKvLu3V3JH7Gx58n7Co8pgtpQU5');

    expect(queries.length).toBe(1);
    expect(queries[0]).toContain('stats1d(order_by: {bucket: desc} limit: 365');
    expect(queries[0]).toContain('{ tvlUsd }');
    expect(queries[0]).not.toContain('interactions');
    expect(queries[0]).not.toContain('sharePx');
    expect(queries[0]).not.toContain('users');
  });

  it('deduplicates concurrent stats requests across the four chart series', async () => {
    const { fetchSpy, queries } = mockGraphQlResponses([{ tvlUsd: 2 }]);

    await Promise.all([
      service.fetchLBGraphData(ChartSeries.day),
      service.fetchLBGraphData(ChartSeries.week),
      service.fetchLBGraphData(ChartSeries.month),
      service.fetchLBGraphData(ChartSeries.year)
    ]);

    expect(fetchSpy).toHaveBeenCalledTimes(5);
    expect(queries.filter((query) => query.includes('stats1d')).length).toBe(1);
    expect(queries.filter((query) => query.includes('quotes1')).length).toBe(4);
  });

  it('does not cache an empty stats response', async () => {
    mockGraphQlResponses();
    const statsSpy = spyOn(service, 'fetchHistoricalStatsByContract').and.returnValues(Promise.resolve([]), Promise.resolve([{ tvlUsd: 4 }]));

    await expectAsync(service.fetchLBGraphData(ChartSeries.day)).toBeResolved();
    expect(service.stats).toBeNull();

    await expectAsync(service.fetchLBGraphData(ChartSeries.week)).toBeResolved();
    expect(statsSpy).toHaveBeenCalledTimes(2);
    expect(service.stats).toEqual([{ tvlUsd: 4 }]);
  });
});
