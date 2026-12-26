interface CustodyWasmModule {
  default: () => Promise<unknown>;
  dkg_group_json: () => string;
  refresh_group_json: (
    device_hex: string,
    service_hex: string,
    recovery_hex: string,
    public_pkg_hex: string,
    drop_delivery: boolean
  ) => string;
  repair_device_share_hex: (
    service_hex: string,
    recovery_hex: string,
    public_pkg_hex: string
  ) => string;
  sign_two_shares_hex: (
    share_a_hex: string,
    share_b_hex: string,
    public_pkg_hex: string,
    message_hex: string
  ) => string;
  sign_single_share_hex: (
    share_hex: string,
    public_pkg_hex: string,
    message_hex: string
  ) => string;
  round1_commit_pair_json: (
    share_a_hex: string,
    share_b_hex: string,
    message_hex: string
  ) => string;
  round1_commit_single_json: (share_hex: string) => string;
  build_signing_package_hex: (
    device_commitments_hex: string,
    service_commitments_hex: string,
    message_hex: string
  ) => string;
  round2_sign_single_hex: (
    share_hex: string,
    nonces_hex: string,
    signing_package_hex: string
  ) => string;
  aggregate_two_shares_hex: (
    id_a: number,
    sig_share_a_hex: string,
    id_b: number,
    sig_share_b_hex: string,
    signing_package_hex: string,
    public_pkg_hex: string
  ) => string;
  tezos_digest_hex: (watermarked_message_hex: string) => string;
  verify_solana_hex: (
    public_key_hex: string,
    message_hex: string,
    signature_hex: string
  ) => boolean;
  verify_tezos_hex: (
    public_key_hex: string,
    watermarked_message_hex: string,
    signature_hex: string
  ) => boolean;
}

interface AuthenticationExtensionsPRFValues {
  first: BufferSource;
  second?: BufferSource;
}

interface AuthenticationExtensionsPRFInputs {
  eval?: AuthenticationExtensionsPRFValues;
}

interface AuthenticationExtensionsPRFOutputs {
  enabled?: boolean;
  results?: { first?: ArrayBuffer; second?: ArrayBuffer };
}

interface AuthenticationExtensionsClientInputs {
  prf?: AuthenticationExtensionsPRFInputs;
}

interface AuthenticationExtensionsClientOutputs {
  prf?: AuthenticationExtensionsPRFOutputs;
}

interface Window {
  __custodyWasm?: CustodyWasmModule;
}
