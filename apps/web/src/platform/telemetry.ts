export type TelemetryEvent = Readonly<{
  name: string;
  attributes?: Readonly<Record<string, string | number | boolean>>;
}>;

export type TelemetrySink = Readonly<{
  reportEvent: (event: TelemetryEvent) => void;
  reportError: (error: unknown, context?: Readonly<Record<string, string>>) => void;
}>;

// Appendix W: no telemetry by default, behind a typed interface with a no-op sink.
export const noopTelemetrySink: TelemetrySink = {
  reportEvent: () => {
    // Intentionally empty no-op sink.
  },
  reportError: () => {
    // Intentionally empty no-op sink.
  }
};
