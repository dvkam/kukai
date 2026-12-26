import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { RouterTestingModule } from '@angular/router/testing';
import { EstimateService, DEFAULT_FEE_PARAMS, parseFeeParams } from './estimate.service';
import { CONSTANTS } from '../../../environments/environment';
import { http_imports, rx, translate_imports, ErrorHandlingService } from '../../../../spec/helpers/service.helper';
import { OperationService } from '../operation/operation.service';
import { of, Observable, NEVER, throwError, timer } from 'rxjs';
import { map } from 'rxjs/operators';
import { OperationsComponent } from '../../components/modals/operations/operations.component';
import { InputValidationService } from '../input-validation/input-validation.service';

import { TranslateService, TranslateLoader, TranslateFakeLoader, TranslateModule } from '@ngx-translate/core';

describe('EstimateService', () => {
  // class to inspect & dependencies
  let service: EstimateService;
  let httpMock: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [http_imports, translate_imports, RouterTestingModule],
      providers: [EstimateService, OperationService, TranslateService, ErrorHandlingService, InputValidationService]
    });

    // service dependencies
    service = TestBed.inject(EstimateService);
    httpMock = TestBed.inject(HttpTestingController);
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });
  it('should be defined', function () {
    expect(service).toBeDefined();
  });
  describe('> Estimate limits/cost for transactions ', () => {
    it('Should estimate batch transaction', async function () {
      const ref = {
        customLimits: [
          {
            gasLimit: 10412,
            storageLimit: 0
          },
          {
            gasLimit: 15591,
            storageLimit: 0
          },
          {
            gasLimit: 10412,
            storageLimit: 0
          }
        ],
        fee: 0.004039,
        burn: 0,
        gas: 36415,
        storage: 0,
        reveal: false
      };
      spyOn(service, 'refreshDynamicFeeParams').and.resolveTo();
      spyOn(service, 'simulate').and.returnValue(
        of(
          JSON.parse(
            '{"contents":[{"kind":"transaction","source":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","fee":"0","counter":"468258","gas_limit":"800000","storage_limit":"60000","amount":"1","destination":"tz1LcuQHNVQEWP2fZjk1QYZGNrfLDwrT3SyZ","metadata":{"balance_updates":[],"operation_result":{"status":"applied","balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1"},{"kind":"contract","contract":"tz1LcuQHNVQEWP2fZjk1QYZGNrfLDwrT3SyZ","change":"1"}],"consumed_gas":"10207","consumed_milligas":"10206001"}}},{"kind":"transaction","source":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","fee":"0","counter":"468259","gas_limit":"800000","storage_limit":"60000","amount":"1","destination":"KT1NXwhVgf7Ge7iS9bCUzMNVJeeB1Eni5kVS","metadata":{"balance_updates":[],"operation_result":{"status":"applied","storage":{"bytes":"00a2d2f0526e018e5c555383c21e213d317db559dc"},"balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1"},{"kind":"contract","contract":"KT1NXwhVgf7Ge7iS9bCUzMNVJeeB1Eni5kVS","change":"1"}],"consumed_gas":"15285", "consumed_milligas":"15284500","storage_size":"232"}}},{"kind":"transaction","source":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","fee":"1000000","counter":"468260","gas_limit":"800000","storage_limit":"60000","amount":"1","destination":"tz1TwVimQy3BywXoSszdFXjT9bSTQrsZYo2u","metadata":{"balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1000000"},{"kind":"freezer","category":"fees","delegate":"tz1Ke2h7sDdakHJQh8WX4Z372du1KChsksyU","cycle":151,"change":"1000000"}],"operation_result":{"status":"applied","balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1"},{"kind":"contract","contract":"tz1TwVimQy3BywXoSszdFXjT9bSTQrsZYo2u","change":"1"},{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-64250"}],"consumed_gas":"10207","consumed_milligas":10207000,"allocated_destination_contract":true}}}]}'
          )
        )
      );
      await service.init(
        'BLU5JYNPCDVhm6pgJsrDp1qQ8abxu9MgFnWWHVyrhRHD3UeKLhp',
        'NetXUdfLh6Gm88t',
        'ProxfordYmVfjWnRcgjWH36fW6PArwqykTFzotUxRs6gmTcZDuH',
        468257,
        'edpkuHo1zj3e9fVky1iq94LQY6tKfMNwkaoBEe3JFiPXxT3i4XkUxU',
        'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb',
        'edpkuHo1zj3e9fVky1iq94LQY6tKfMNwkaoBEe3JFiPXxT3i4XkUxU'
      );
      const result = new Promise((resolve, reject) => {
        service.estimateTransactions(
          JSON.parse(
            '[{"destination":"tz1LcuQHNVQEWP2fZjk1QYZGNrfLDwrT3SyZ","amount":3,"gasLimit":0,"storageLimit":0},{"destination":"KT1NXwhVgf7Ge7iS9bCUzMNVJeeB1Eni5kVS","amount":5,"gasLimit":0,"storageLimit":0},{"destination":"tz1TwVimQy3BywXoSszdFXjT9bSTQrsZYo2u","amount":7,"gasLimit":0,"storageLimit":0}]'
          ),
          'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb',
          '',
          (res) => {
            if (res?.error) {
              reject(res.error);
            } else if (res) {
              resolve(res);
            }
          }
        );
      });
      expect(await result).toEqual(ref);
    });
    /*
    it('Should estimate contract invocation', async function () {
      spyOn(service, 'simulate').and.returnValue(of(JSON.parse('{"contents":[{"kind":"transaction","source":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","fee":"1000000","counter":"468258","gas_limit":"800000","storage_limit":"60000","amount":"1500000","destination":"KT1NVzGBXKiD4QoxomkBf3Dphu5RPWtkL9eR","parameters":{"entrypoint":"default","value":{"prim":"Left","args":[{"prim":"Pair","args":[{"string":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb"},{"prim":"Pair","args":[{"prim":"Some","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"bytes":"426c6162"},{"prim":"True"}]},{"bytes":""}]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"int":"9000"},[]]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"int":"0"},{"prim":"True"}]},{"prim":"Pair","args":[{"int":"6"},{"prim":"Pair","args":[{"int":"1"},{"int":"0"}]}]}]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"True"},{"int":"16383"}]},{"prim":"Pair","args":[{"int":"100"},{"prim":"True"}]}]}]}]}]}]},{"prim":"None"}]}]}]}},"metadata":{"balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1000000"},{"kind":"freezer","category":"fees","delegate":"tz1Ke2h7sDdakHJQh8WX4Z372du1KChsksyU","cycle":155,"change":"1000000"}],"operation_result":{"status":"applied","storage":{"prim":"Pair","args":[{"int":"538"},{"prim":"Pair","args":[{"bytes":"000051bc0c385a7324d420517f711d7b84f7fe01f2e7"},{"prim":"Pair","args":[{"int":"1500000"},{"int":"500000"}]}]}]},"big_map_diff":[{"action":"update","big_map":"538","key_hash":"exprvH7yBvk23mUdmAGDfw1ymEa2yVpFWkfyybdMhypf73w8Kmbm5D","key":{"bytes":"00a2d2f0526e018e5c555383c21e213d317db559dc"},"value":{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"Some","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"bytes":"426c6162"},{"prim":"True"}]},{"bytes":""}]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"int":"9000"},[]]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"Pair","args":[{"int":"0"},{"prim":"True"}]},{"prim":"Pair","args":[{"int":"6"},{"prim":"Pair","args":[{"int":"1"},{"int":"0"}]}]}]},{"prim":"Pair","args":[{"prim":"Pair","args":[{"prim":"True"},{"int":"16383"}]},{"prim":"Pair","args":[{"int":"100"},{"prim":"True"}]}]}]}]}]}]},{"prim":"None"}]},{"int":"1582620786"}]}}],"balance_updates":[{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-151000"},{"kind":"contract","contract":"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb","change":"-1500000"},{"kind":"contract","contract":"KT1NVzGBXKiD4QoxomkBf3Dphu5RPWtkL9eR","change":"1500000"}],"consumed_gas":"50808","storage_size":"18636","paid_storage_size_diff":"151"}}}]}')));
      await service.init('BKsYq2nm7vFWggRW3G9u3sWNydH1emZAgFJmEtYjEdNAN2v4hYd', 'NetXUdfLh6Gm88t', 468257, 'edpkuHo1zj3e9fVky1iq94LQY6tKfMNwkaoBEe3JFiPXxT3i4XkUxU', 'edpkuHo1zj3e9fVky1iq94LQY6tKfMNwkaoBEe3JFiPXxT3i4XkUxU', 'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb');
      const ans = await service.estimate(
        JSON.parse('[{"to":"KT1NVzGBXKiD4QoxomkBf3Dphu5RPWtkL9eR","amount":1.5,"gasLimit":0,"storageLimit":0,"entrypoint":"","params":"(Left (Pair \\\"tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb\\\" (Pair (Some (Pair (Pair (Pair 0x426c6162 True) 0x) (Pair (Pair 9000 {}) (Pair (Pair (Pair 0 True) (Pair 6 (Pair 1 0))) (Pair (Pair True 16383) (Pair 100 True)))))) None)))"}]'),
        'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb',
        true);
      const ref = {
        customLimits: [{
          gasLimit: 50908,
          storageLimit: 151
        }],
        fee: 0.005483,
        burn: 0.151,
        gas: 50908,
        storage: 151
      };
      expect(ans).toEqual(ref);
    });*/
  });
  describe('> Fee parameters (mempool filter)', () => {
    const previewnetParams = { minimalFees: 100, nanotezPerGas: 45, nanotezPerByte: 4000 };
    it('Should default to L1 values', () => {
      expect(service.feeParams).toEqual(DEFAULT_FEE_PARAMS);
      expect(DEFAULT_FEE_PARAMS).toEqual({ minimalFees: 100, nanotezPerGas: 100, nanotezPerByte: 1000 });
    });
    it('Should parse a Tezos X mempool filter response', () => {
      expect(
        parseFeeParams({
          minimal_fees: '100',
          minimal_nanotez_per_gas_unit: ['45', '1'],
          minimal_nanotez_per_byte: ['4000', '1'],
          replace_by_fee_factor: ['21', '20']
        })
      ).toEqual(previewnetParams);
    });
    it('Should fall back to defaults for missing or invalid fields', () => {
      expect(parseFeeParams(null)).toEqual(DEFAULT_FEE_PARAMS);
      expect(parseFeeParams({})).toEqual(DEFAULT_FEE_PARAMS);
      expect(
        parseFeeParams({
          minimal_fees: 'abc',
          minimal_nanotez_per_gas_unit: ['45', '0'],
          minimal_nanotez_per_byte: ['4000']
        })
      ).toEqual(DEFAULT_FEE_PARAMS);
      // ratios are rounded up to whole nanotez: 45/2 -> 23
      expect(parseFeeParams({ minimal_fees: '0', minimal_nanotez_per_gas_unit: ['45', '2'] })).toEqual({
        minimalFees: 0,
        nanotezPerGas: 23,
        nanotezPerByte: DEFAULT_FEE_PARAMS.nanotezPerByte
      });
    });
    it('Should keep current parameters for fields missing from a partial response', () => {
      expect(parseFeeParams({}, previewnetParams)).toEqual(previewnetParams);
      expect(parseFeeParams({ minimal_nanotez_per_gas_unit: ['60', '1'] }, previewnetParams)).toEqual({ ...previewnetParams, nanotezPerGas: 60 });
    });
    it('Should use fetched parameters after refresh', async () => {
      const operationService = TestBed.inject(OperationService);
      spyOn(operationService, 'getMempoolFilter').and.returnValue(
        of({ minimal_fees: '100', minimal_nanotez_per_gas_unit: ['45', '1'], minimal_nanotez_per_byte: ['4000', '1'] })
      );
      await service.refreshDynamicFeeParams();
      expect(service.feeParams).toEqual(previewnetParams);
    });
    it('Should keep previous parameters when the fetch fails', async () => {
      const operationService = TestBed.inject(OperationService);
      spyOn(operationService, 'getMempoolFilter').and.returnValue(
        new Observable((subscriber) => {
          subscriber.error(new Error('network'));
        })
      );
      service.feeParams = previewnetParams;
      await service.refreshDynamicFeeParams();
      expect(service.feeParams).toEqual(previewnetParams);
    });
    it('Should recommend fee with L1 defaults', () => {
      // 100 + 1 * (200 + 10) + 0.1 * 10412 = 1351.2 -> 1352 mutez
      expect(service.recommendFee([{ gasLimit: 10412, storageLimit: 0 }], false, 200, DEFAULT_FEE_PARAMS)).toEqual(0.001352);
      // reveal adds 300 gas and 10 bytes: 100 + 220 + 0.1 * 10712 = 1391.2 -> 1392 mutez
      expect(service.recommendFee([{ gasLimit: 10412, storageLimit: 0 }], true, 200, DEFAULT_FEE_PARAMS)).toEqual(0.001392);
    });
    it('Should recommend fee with Tezos X parameters', () => {
      // 100 + 4 * (200 + 10) + 0.045 * 10412 = 1408.54 -> 1409 mutez
      expect(service.recommendFee([{ gasLimit: 10412, storageLimit: 0 }], false, 200, previewnetParams)).toEqual(0.001409);
      // higher gas price: 53 nanotez per gas -> 100 + 840 + 0.053 * 10412 = 1491.84 -> 1492 mutez
      expect(service.recommendFee([{ gasLimit: 10412, storageLimit: 0 }], false, 200, { ...previewnetParams, nanotezPerGas: 53 })).toEqual(0.001492);
    });
    it('Should skip minimal_fees on Tezos X', () => {
      const tezosX = CONSTANTS.TEZOS_X;
      CONSTANTS.TEZOS_X = true;
      try {
        // 4 * (200 + 10) + 0.045 * 10412 = 1308.54 -> 1309 mutez, no 100 mutez base term
        expect(service.recommendFee([{ gasLimit: 10412, storageLimit: 0 }], false, 200, previewnetParams)).toEqual(0.001309);
      } finally {
        CONSTANTS.TEZOS_X = tezosX;
      }
    });
  });
  describe('> Queue ', () => {
    const transfer = (destination: string) => [{ kind: 'transaction', destination, amount: '1' }];
    const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

    beforeEach(() => spyOn((service as any).utilsService, 'sleep').and.resolveTo());

    it('Should estimate again after a preload timeout', async () => {
      const estimate = spyOn<any>(service, '_estimate').and.resolveTo({ fee: 1 });
      const timedOut = jasmine.createSpy('timed out');
      const waiting = jasmine.createSpy('waiting');
      const later = jasmine.createSpy('later');
      service.estimateTransactions(transfer('tz1First'), 'tz1Sender', '', timedOut);
      service.estimateTransactions(transfer('tz1Second'), 'tz1Sender', '', waiting);
      await settle();
      expect(timedOut).toHaveBeenCalledOnceWith({ error: { message: service.tooSlowPreloadError } });
      expect(waiting).toHaveBeenCalledOnceWith({ error: { message: service.tooSlowPreloadError } });
      expect(estimate).not.toHaveBeenCalled();

      service.hash = 'BLhead';
      service.estimateTransactions(transfer('tz1Third'), 'tz1Sender', '', later);
      await settle();
      expect(later).toHaveBeenCalledOnceWith({ fee: 1 });
    });

    it('Should estimate every request with its own token', async () => {
      service.hash = 'BLhead';
      const estimate = spyOn<any>(service, '_estimate').and.resolveTo({ fee: 1 });
      service.estimateTransactions(transfer('tz1First'), 'tz1Sender', '', () => {});
      service.estimateTransactions(transfer('tz1Second'), 'tz1Sender', 'KT1Token:0', () => {});
      await settle();
      expect(estimate.calls.allArgs().map(([, , token]) => token)).toEqual(['', 'KT1Token:0']);
    });

    it('Should continue when reloading an old counter fails', async () => {
      service.hash = 'BLhead';
      const estimate = spyOn<any>(service, '_estimate').and.rejectWith({ message: 'An operation assumed a contract counter in the past' });
      spyOn(service, 'preLoadData').and.rejectWith(new Error('node unavailable'));
      const first = jasmine.createSpy('first');
      const later = jasmine.createSpy('later');
      service.estimateTransactions(transfer('tz1First'), 'tz1Sender', '', first);
      await settle();
      expect(first).toHaveBeenCalledOnceWith({ error: { message: 'An operation assumed a contract counter in the past' } });
      estimate.and.resolveTo({ fee: 1 });
      service.estimateTransactions(transfer('tz1Second'), 'tz1Sender', '', later);
      await settle();
      expect(later).toHaveBeenCalledOnceWith({ fee: 1 });
    });

    describe('with the data of another account', () => {
      const own = { pkh: 'tz1Own', pk: 'edpkOwn' };
      const dapp = { pkh: 'tz1DApp', pk: 'edpkDApp' };
      const load = ({ pkh, pk }: typeof own) => service.init('BLhead', 'chain', 'proto', 1, null, pk, pkh);

      it('Should load the account of the request first', async () => {
        const preload = spyOn(service, 'preLoadData').and.callFake(async (pkh, pk) => load({ pkh, pk }));
        const used: string[] = [];
        spyOn<any>(service, '_estimate').and.callFake(async () => void used.push(`${service.pkh} ${service.pk}`));
        load(dapp);
        service.estimateTransactions(transfer('tz1First'), own.pkh, '', () => {}, own);
        await settle();
        service.estimateTransactions(transfer('tz1Second'), own.pkh, '', () => {}, own);
        await settle();
        expect(used).toEqual(['tz1Own edpkOwn', 'tz1Own edpkOwn']);
        expect(preload).toHaveBeenCalledTimes(1);
      });

      it('Should report an error when that account cannot be loaded', async () => {
        spyOn(service, 'preLoadData').and.rejectWith(new Error('node unavailable'));
        const estimate = spyOn<any>(service, '_estimate');
        const callback = jasmine.createSpy('callback');
        load(dapp);
        service.estimateTransactions(transfer('tz1First'), own.pkh, '', callback, own);
        await settle();
        expect(callback).toHaveBeenCalledOnceWith({ error: { message: service.tooSlowPreloadError } });
        expect(estimate).not.toHaveBeenCalled();
      });

      it('Should count the storage of the right account when another one is loaded during the simulation', async () => {
        const contents = [
          {
            kind: 'transaction',
            source: own.pkh,
            destination: 'tz1New',
            amount: '1',
            fee: '0',
            metadata: {
              operation_result: {
                status: 'applied',
                consumed_milligas: '1000000',
                balance_updates: [
                  { contract: own.pkh, change: '-1' },
                  { contract: own.pkh, change: '-64250' }
                ]
              }
            }
          }
        ];
        spyOn(service, 'simulate').and.callFake(() => {
          load(dapp);
          return of({ contents });
        });
        spyOn((service as any).operationService, 'createTransactionObject').and.returnValue({});
        spyOn((service as any).operationService, 'localForge').and.returnValue(of('00'));
        const callback = jasmine.createSpy('callback');
        load(own);
        service.estimateTransactions(transfer('tz1New'), own.pkh, '', callback, own);
        await settle();
        expect(callback.calls.mostRecent().args[0].storage).toBe(257);
      });
    });
  });

  describe('with real account loading', () => {
    const own = { pkh: 'tz1VSUr8wwNhLAzempoch5d6hLRiTh8Cjcjb', pk: 'edpktubBcCqnS8pUJaYyf7dqqvSR3CgTcLRXKP8L6AubzoZxTjYGpT' };
    const dapp = { pkh: 'tz1aSkwEot3L2kmUvcoxzjMomb9mvBNuzFK6', pk: 'edpktubBcCqnS8pUJaYyf7dqqvSR3CgTcLRXKP8L6AubzoZxTjYGpT' };
    const HASH = 'BLZisMgE9cb7nf1yaEHB3QfU53uavjmJyC11DVto5gKmS6zrYe9';
    const tx = [{ kind: 'transaction', destination: 'tz1gjaF81ZRRvdzjobyfVNsAeSC6PScjfQwN', amount: '1' }];
    const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
    let op: any;
    beforeEach(() => {
      op = (service as any).operationService;
      service.init(HASH, 'chain', 'proto', 1, null, dapp.pk, dapp.pkh);
    });
    it('Should answer when the reload never answers', async () => {
      spyOn((service as any).utilsService, 'sleep').and.resolveTo();
      spyOn(op, 'getHeader').and.returnValue(NEVER);
      spyOn(op, 'getRpc').and.returnValue(NEVER);
      const first = jasmine.createSpy('first');
      service.estimateTransactions(structuredClone(tx), own.pkh, '', first, own);
      await wait(20);
      expect(first).toHaveBeenCalledOnceWith({ error: { message: service.tooSlowPreloadError } });
    });
    it('Should estimate again after one failed reload', async () => {
      spyOn((service as any).utilsService, 'sleep').and.resolveTo();
      const header = spyOn(op, 'getHeader').and.returnValue(throwError(() => new Error('offline')));
      spyOn(op, 'getRpc').and.callFake((u: string) => of(u.endsWith('counter') ? '1' : null));
      spyOn<any>(service, '_estimate').and.resolveTo({ fee: 1 });
      const first = jasmine.createSpy('first');
      const second = jasmine.createSpy('second');
      service.estimateTransactions(structuredClone(tx), own.pkh, '', first, own);
      await wait(20);
      expect(first).toHaveBeenCalledOnceWith({ error: { message: service.tooSlowPreloadError } });
      header.and.returnValue(of({ hash: HASH, chain_id: 'c', protocol: 'p' }));
      service.estimateTransactions(structuredClone(tx), own.pkh, '', second, own);
      await wait(20);
      expect(second).toHaveBeenCalledOnceWith({ fee: 1 });
    });
    it('Should estimate again after the reload for an old counter failed', async () => {
      spyOn((service as any).utilsService, 'sleep').and.resolveTo();
      const header = spyOn(op, 'getHeader').and.returnValue(throwError(() => new Error('offline')));
      spyOn(op, 'getRpc').and.callFake((u: string) => of(u.endsWith('counter') ? '1' : null));
      const est = spyOn<any>(service, '_estimate').and.rejectWith({ message: 'An operation assumed a contract counter in the past' });
      service.estimateTransactions(structuredClone(tx), dapp.pkh, '', () => {}, dapp);
      await wait(20);
      est.and.resolveTo({ fee: 1 });
      header.and.returnValue(of({ hash: HASH, chain_id: 'c', protocol: 'p' }));
      const second = jasmine.createSpy('second');
      service.estimateTransactions(structuredClone(tx), dapp.pkh, '', second, dapp);
      await wait(20);
      expect(second).toHaveBeenCalledOnceWith({ fee: 1 });
    });
    for (const draftIsWaiting of [false, true]) {
      it(`Should leave the operations dialog with bytes to sign, draft estimating: ${draftIsWaiting}`, async () => {
        spyOn(op, 'getHeader').and.returnValue(timer(5).pipe(map(() => ({ hash: HASH, chain_id: 'c', protocol: 'p' }))));
        spyOn(op, 'getRpc').and.callFake((u: string) => timer(5).pipe(map(() => (u.endsWith('counter') ? '1' : own.pk))));
        spyOn<any>(service, '_estimate').and.resolveTo({ fee: 1 });
        spyOn<any>(service, '_estimateOperations').and.callFake(async () => {
          if (draftIsWaiting) service.estimateTransactions(structuredClone(tx), own.pkh, '', () => {}, own);
          await wait(50);
          return { customLimits: [{ gasLimit: 200, storageLimit: 0 }], fee: 0.0004, burn: 0, gas: 200, storage: 0, reveal: false };
        });
        const operations = [{ kind: 'transaction', destination: tx[0].destination, amount: '1' }];
        const c: any = Object.assign(Object.create(OperationsComponent.prototype), {
          name: 'operations',
          operations,
          account: { ...dapp, address: dapp.pkh },
          estimateService: service,
          inputValidationService: TestBed.inject(InputValidationService),
          operationService: op,
          externalRequest: { operationRequest: { operationDetails: operations } },
          customFee: { fee: '', gas: '', storage: '' },
          messageService: { startSpinner: async () => {}, stopSpinner: async () => {}, addError: () => {} },
          walletService: { wallet: {} },
          subscriptions: { add: () => {} },
          subjectService: { confirmedOp: { subscribe: () => {} } }
        });
        expect(await c.estimateFees()).toBeTrue();
        c.openModal();
        clearInterval(c.interval);
        await wait(100);
        expect(c.opbytes).toMatch(/^03[0-9a-f]+$/);
        const bytes = c.opbytes;
        service.init(HASH, 'chain', 'proto', 1, null, own.pk, own.pkh);
        await c.prepareOperations();
        expect(c.opbytes).withContext('another account is loaded').toBe(bytes);
      });
    }
  });
});
