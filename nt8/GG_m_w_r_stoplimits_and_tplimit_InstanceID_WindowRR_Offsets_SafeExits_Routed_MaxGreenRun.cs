// =============================================================================
// GENERATED FILE - DO NOT EDIT BY HAND.
// Produced by nt8/gg_sync.py from RR_m_w_r_stoplimits_and_tplimit_InstanceID_WindowRR_Offsets_SafeExits_Routed_MaxRedRun.cs.
// Change the RTL source instead, run `python gg_sync.py --write`, review the
// diff, and confirm `python gg_sync.py` then reports every file up to date.
// =============================================================================
#region Using declarations
using System;
using NinjaTrader.Cbi;
using NinjaTrader.Gui;
using NinjaTrader.Gui.Chart;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.AddOns;
using System.ComponentModel;
using System.ComponentModel.DataAnnotations;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
#endregion

// -----------------------------------------------------------------------------
// Routed variant of RRLongTimeWinStopLimitTPlimitGAPWindowRROffsetsSafeExits.
//
// The routed strategy plus an optional consecutive-green-run entry cap.
// MaxGreenRun=0 disables the green-run cap. Red/doji bars preserve pending entries.
// An enabled cap is an intentional strategy change; prior signal_router.py
// results do not include it.
//
//   * RealtimeErrorHandling stays IgnoreAllErrors, as in the original.
//   * A new green candle re-prices the working entry IN PLACE (managed API), so an
//     entry order is continuously live - no cancel/resubmit gap.
//   * Entry gates include the optional green-run cap, window, R:R, gap, PropFirm's 30%
//     MAE limit, plus the router claim, a one-time startup preflight, and the
//     book quorum.
//   * End-of-session flattening is NinjaTrader's built-in handling only.
//
// Core order flow is preserved: latest-green-candle stop-limit entry, zero-band
// candle-low stop-limit protection, bar-close take-profit limit. Deliberate
// divergences are documented in project_memory/DECISIONS.md and README.md,
// notably the gap-skipped-candle setup fix and emergency invalid-setup exits.
// A stop-limit still unfilled 60 seconds after the stop price is observed is
// cancelled before a market exit. This intentionally changes gap-loss outcomes.
//
// Requires: bin\Custom\AddOns\PropRouterGG.cs
// -----------------------------------------------------------------------------

namespace NinjaTrader.NinjaScript.Strategies
{
    public class GGLongTimeWinStopLimitTPlimitGAPWindowRROffsetsSafeExitsRoutedGreenRun : Strategy
    {
        // Bump on every behaviour change; printed at startup and shown as the
        // strategy description, so the Output window shows which build is running.
        private const string ScriptVersion = "2026.12.02";

        private Order longOrder;
        private Order entryTimeoutOrder;
        private DateTime entryTriggeredAt = Core.Globals.MinDate;
        private bool entryTimeoutCancelRequested;
        private DateTime lastEntryTimeoutCancelAttempt = Core.Globals.MinDate;
        private int entryTimeoutExecuted;
        // Stop-limit escape runs independently of Calculate.OnBarClose.
        private System.Timers.Timer stopFallbackTimer;
        private int stopFallbackTimerQueued;
        private DateTime stopTriggeredAt = Core.Globals.MinDate;
        private bool stopFallbackRequested;
        private bool stopFallbackSubmitting;
        private DateTime lastStopFallbackAttempt = Core.Globals.MinDate;
        private Order stopFallbackOrder;
        private Order stopFallbackEntryOrder;
        private readonly Dictionary<Order, int> stopFallbackExecutions = new Dictionary<Order, int>();
        // Consecutive fallback exits that ended without a fill. The fallback halts at
        // the cap instead of retrying forever: on 2026-10-26 a liquidated account
        // rejected 9,880 exits in three hours ("administrators only").
        private const int MaxStopFallbackFailures = 3;
        private int stopFallbackFailures;
        private Order lastFailedStopFallbackOrder;
        // Latched until NinjaTrader restarts once this seat's exits are unsafe to send.
        private bool exitsHalted;
        private string StopFallbackName => $"GG_StopTimeoutExit_{InstanceId}";
        // Bar whose signal produced the currently working entry order. Red/doji
        // bars preserve this setup; a rejected later green signal can invalidate it.
        private DateTime entryOrderBarTime = Core.Globals.MinDate;
        private int entryOrderBar = -1;
        private double pendingStopPrice;
        private double entryPrice;
        private double riskPerTrade;
        private double pendingRiskReward;
        private double positionRiskReward;
        private bool takeProfitSubmitted;
        private sealed class EntrySetup
        {
            public readonly DateTime SignalTime;
            public readonly double EntryPrice;
            public readonly double StopPrice;
            public readonly double Risk;
            public readonly double RiskReward;

            public EntrySetup(DateTime signalTime, double entryPrice, double stopPrice,
                double risk, double riskReward)
            {
                SignalTime = signalTime;
                EntryPrice = entryPrice;
                StopPrice = stopPrice;
                Risk = risk;
                RiskReward = riskReward;
            }
        }

        private readonly object entrySetupsSync = new object();
        private readonly Dictionary<Order, EntrySetup> entrySetupsByOrder =
            new Dictionary<Order, EntrySetup>();
        private readonly Dictionary<string, EntrySetup> entrySetupsById =
            new Dictionary<string, EntrySetup>(StringComparer.Ordinal);
        private EntrySetup submittingEntrySetup;
        private readonly List<EntrySetup> recentEntrySetups = new List<EntrySetup>();
        private DateTime pendingWithoutOrderSince = Core.Globals.MinDate;
        private bool pausedAnnounced;
        private readonly object exitOrdersSync = new object();
        private readonly List<Order> stopOrders = new List<Order>();
        private readonly List<Order> takeProfitOrders = new List<Order>();
        private bool lastWindowState = false;
        private SessionIterator sessionIterator;

        // Router plumbing
        private volatile bool routerRegistered;
        private Guid routerLease = Guid.Empty;
        // Set ONLY by the one-time preflight in RegisterSeat. No in-session condition
        // sets this, so a transient order error can never disarm a running seat.
        private volatile bool startupInterlocked;
        private DateTime lastRouterHeartbeatUtc = Core.Globals.MinDate;
        private string lastRouterFailure = string.Empty;
        private DateTime lastRouterFailureUtc = Core.Globals.MinDate;
        private readonly object routerStatusSync = new object();
        private readonly object routerEquitySync = new object();
        private SeatStatusGG routerSeatStatus = SeatStatusGG.Free;
        private bool strategyPositionFlat = true;

        // Derived signal names — all unique per instance to prevent cross-instance interference
        private string EntrySignalName    => $"GG_Long1_{InstanceId}";
        private string StopLossSignalName => $"GG_StopLimit_{InstanceId}";
        private string StopMarketName     => $"GG_StopMarket_{InstanceId}";
        private string StopRejectExitName => $"GG_StopRejectExit_{InstanceId}";
        private string TakeProfitName     => $"GG_RR_Limit_{InstanceId}";
        private string EmergencyExitName  => $"GG_InvalidStopExit_{InstanceId}";
        private int EntryQuantity         => UseCustomQuantity ? CustomQuantity : DefaultQuantity;

		// ===== INSTANCE ID =====
		[NinjaScriptProperty]
		[Range(1, int.MaxValue)]
		[Display(Name = "Instance ID", Order = 0, GroupName = "Risk Management",
		         Description = "Unique ID per chart instance — prevents cross-instance order interference when running multiple copies")]
		public int InstanceId { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Use Custom Quantity", Order = 2, GroupName = "Risk Management")]
        public bool UseCustomQuantity { get; set; }

        [NinjaScriptProperty]
        [Range(1, int.MaxValue)]
        [Display(Name = "Custom Quantity", Order = 3, GroupName = "Risk Management")]
        public int CustomQuantity { get; set; }

		// ===== OFFSETS =====
        [NinjaScriptProperty]
        [Range(0, int.MaxValue)]
        [Display(Name = "Exit Offset (ticks)", Order = 5, GroupName = "Risk Management")]
        public int ExitOffset { get; set; }

        // ===== GREEN-RUN ENTRY FILTER =====
        [NinjaScriptProperty]
        [Range(0, int.MaxValue)]
        [Display(Name = "MaxGreenRun (0 = off)", Order = 0, GroupName = "Entry Filters",
                 Description = "Maximum consecutive green candles including the signal. 0 disables the cap. Red/doji bars break the run. Use the same value on every seat in the book; rejected signals expire the pending entry.")]
        public int MaxGreenRun { get; set; }

        [NinjaScriptProperty]
        [Range(0, int.MaxValue)]
        [Display(Name = "Entry expiry (bars, 0 = off)", Order = 1, GroupName = "Entry Filters",
                 Description = "Cancel a pending entry whose buy stop was not reached within this many bars after its signal. A new signal that re-prices the entry restarts the count. A reached but unfilled entry keeps the 25-minute timeout. Use the same value on every seat in the book.")]
        public int EntryExpiryBars { get; set; }

        // ===== SIGNAL ROUTING =====
        [NinjaScriptProperty]
        [Display(Name = "Routing Mode", Order = 0, GroupName = "Signal Routing",
                 Description = "NONE of these is a dry run — all three submit real orders. " +
                               "Routed = only signals the router sends here (an unseeded seat trades nothing). " +
                               "UnroutedLogOnly = trades EVERY enabled window, router only logs. " +
                               "Unrouted = trades EVERY enabled window, no router. " +
                               "To trade without real orders, use simulation accounts; independent seats need distinct accounts.")]
        public PropRouterModeGG RoutingMode { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Book ID", Order = 1, GroupName = "Signal Routing",
                 Description = "Seats only compete against seats in the same book. Keep Sim and Live on separate book IDs.")]
        public string BookId { get; set; }

        [NinjaScriptProperty]
        [Range(1, 20)]
        [Display(Name = "R — copies per signal", Order = 2, GroupName = "Signal Routing",
                 Description = "Requested market exposure. Must be the SAME on every instance in the book. Capacity needs K >= 5R.")]
        public int GlobalCopies { get; set; }

        [NinjaScriptProperty]
        [Range(1, 100)]
        [Display(Name = "Expected seats in book", Order = 3, GroupName = "Signal Routing",
                 Description = "Fail-closed quorum. Routing stays disarmed until exactly this many matching, seeded, connected seats are fresh.")]
        public int ExpectedSeats { get; set; }

        [NinjaScriptProperty]
        [Range(0.01, double.MaxValue)]
        [Display(Name = "Seat starting balance", Order = 4, GroupName = "Signal Routing",
                 Description = "This account's starting balance. The drawdown floor is measured against it.")]
        public double SeatStartBalance { get; set; }

        [NinjaScriptProperty]
        [Range(0.01, double.MaxValue)]
        [Display(Name = "Seat trailing drawdown", Order = 5, GroupName = "Signal Routing",
                 Description = "This account's max trailing drawdown in dollars — 1500 on a 25K seat, 2500 on a 50K seat.")]
        public double SeatDrawdown { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name = "Frozen floor offset", Order = 6, GroupName = "Signal Routing",
                 Description = "Profit above the starting balance at which the trailing floor stops rising. PropFirm: 100.")]
        public double SeatFrozenOffset { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Track peak on unrealized", Order = 7, GroupName = "Signal Routing",
                 Description = "True = NetLiquidation, for an intraday trailing drawdown. False = CashValue, for an end-of-day rule.")]
        public bool UseUnrealizedEquity { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Require headroom covers stop", Order = 8, GroupName = "Signal Routing",
                 Description = "Optional safety: skip any seat whose headroom is smaller than this trade's initial stop risk. Off matches the study exactly.")]
        public bool RequireHeadroomCoversStop { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Seat paused", Order = 10, GroupName = "Signal Routing",
                 Description = "Temporarily exclude THIS account from new allocations, e.g. while a " +
                               "payout request is pending and the balance must not move. The seat stays " +
                               "registered and counted toward quorum, so the other seats keep trading. " +
                               "It still manages any position it already holds. Disable and re-enable " +
                               "this one strategy to apply a change.")]
        public bool SeatPaused { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Acknowledged orphan order IDs", Order = 9, GroupName = "Signal Routing",
                 Description = "Normally empty. To clear a startup block caused by an order stuck in state " +
                               "Unknown, confirm at the broker that it is not live, then paste the id the " +
                               "interlock message prints. Separate several with ';'. This names ONE dead " +
                               "order, so a future orphan still blocks correctly - leave it set rather than " +
                               "clearing it after the seat starts.")]
        public string AcknowledgeOrphanOrderIds { get; set; }

        // ===== RISK/REWARD BY TIME WINDOW =====
        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="00:00-01:00", Order=0, GroupName="Window Risk/Reward")]
        public double RR00 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="01:00-02:00", Order=1, GroupName="Window Risk/Reward")]
        public double RR01 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="02:00-03:00", Order=2, GroupName="Window Risk/Reward")]
        public double RR02 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="03:00-04:00", Order=3, GroupName="Window Risk/Reward")]
        public double RR03 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="04:00-05:00", Order=4, GroupName="Window Risk/Reward")]
        public double RR04 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="05:00-06:00", Order=5, GroupName="Window Risk/Reward")]
        public double RR05 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="06:00-07:00", Order=6, GroupName="Window Risk/Reward")]
        public double RR06 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="07:00-08:00", Order=7, GroupName="Window Risk/Reward")]
        public double RR07 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="08:00-09:00", Order=8, GroupName="Window Risk/Reward")]
        public double RR08 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="09:00-10:00", Order=9, GroupName="Window Risk/Reward")]
        public double RR09 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="10:00-11:00", Order=10, GroupName="Window Risk/Reward")]
        public double RR10 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="11:00-12:00", Order=11, GroupName="Window Risk/Reward")]
        public double RR11 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="12:00-13:00", Order=12, GroupName="Window Risk/Reward")]
        public double RR12 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="13:00-14:00", Order=13, GroupName="Window Risk/Reward")]
        public double RR13 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="14:00-15:00", Order=14, GroupName="Window Risk/Reward")]
        public double RR14 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="15:00-16:00", Order=15, GroupName="Window Risk/Reward")]
        public double RR15 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="16:00-17:00", Order=16, GroupName="Window Risk/Reward")]
        public double RR16 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="17:00-18:00", Order=17, GroupName="Window Risk/Reward")]
        public double RR17 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="18:00-19:00", Order=18, GroupName="Window Risk/Reward")]
        public double RR18 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="19:00-20:00", Order=19, GroupName="Window Risk/Reward")]
        public double RR19 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="20:00-21:00", Order=20, GroupName="Window Risk/Reward")]
        public double RR20 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="21:00-22:00", Order=21, GroupName="Window Risk/Reward")]
        public double RR21 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="22:00-23:00", Order=22, GroupName="Window Risk/Reward")]
        public double RR22 { get; set; }

        [NinjaScriptProperty]
        [Range(0.0, double.MaxValue)]
        [Display(Name="23:00-00:00", Order=23, GroupName="Window Risk/Reward")]
        public double RR23 { get; set; }

        // ===== TIME WINDOW INPUTS =====
		[NinjaScriptProperty]
		[Display(Name = "Use Trade Window", Order = 0, GroupName = "Trade Windows")]
		[Browsable(false)]
		public bool UseTradeWindow { get; set; }

        [NinjaScriptProperty]
        [Display(Name="00:00–01:00", Order=1, GroupName="Trade Windows")]
        [Browsable(false)]
        public bool W00 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="01:00–02:00", Order=2, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W01 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="02:00–03:00", Order=3, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W02 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="03:00–04:00", Order=4, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W03 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="04:00–05:00", Order=5, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W04 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="05:00–06:00", Order=6, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W05 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="06:00–07:00", Order=7, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W06 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="07:00–08:00", Order=8, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W07 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="08:00–09:00", Order=9, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W08 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="09:00–10:00", Order=10, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W09 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="10:00–11:00", Order=11, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W10 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="11:00–12:00", Order=12, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W11 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="12:00–13:00", Order=13, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W12 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="13:00–14:00", Order=14, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W13 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="14:00–15:00", Order=15, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W14 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="15:00–16:00", Order=16, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W15 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="16:00–17:00", Order=17, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W16 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="17:00–18:00", Order=18, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W17 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="18:00–19:00", Order=19, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W18 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="19:00–20:00", Order=20, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W19 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="20:00–21:00", Order=21, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W20 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="21:00–22:00", Order=22, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W21 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="22:00–23:00", Order=23, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W22 { get; set; }

		[NinjaScriptProperty]
		[Display(Name="23:00–00:00", Order=24, GroupName="Trade Windows")]
		[Browsable(false)]
		public bool W23 { get; set; }

        private bool[] tradeWindows;
        private double[] windowRiskRewards;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "GGLongTimeWinStopLimitTPlimitGAPWindowRROffsetsSafeExitsRoutedGreenRun";
                Description = "Version " + ScriptVersion;
                Calculate = Calculate.OnBarClose;
                EntriesPerDirection = 1;
                EntryHandling = EntryHandling.UniqueEntries;
                BarsRequiredToTrade = 5;
                IsExitOnSessionCloseStrategy = true;
                ExitOnSessionCloseSeconds = 120;
                StartBehavior = StartBehavior.ImmediatelySubmit;
                IsUnmanaged = false;
                // Fidelity setting from the original strategy. There is no complete custom
                // rejection state machine: errors are logged, but NinjaTrader does not
                // automatically cancel/flatten/stop this strategy. StopCancelClose would change
                // outcomes by flattening at market on a transient rejection.
                RealtimeErrorHandling = RealtimeErrorHandling.IgnoreAllErrors;
                InstanceId = 1;
                UseCustomQuantity = false;
                CustomQuantity = 1;
                ExitOffset = 0;
                MaxGreenRun = 0; // Disabled by default, matching the MT5 variant.
                EntryExpiryBars = 0; // Off by default: untriggered entries stay working.
                UseTradeWindow = true;

                // Default is the fail-closed option: with no seeded peak in peaks_<book>.csv,
                // Routed selects nothing and the strategy trades nothing. The unrouted modes
                // submit on every enabled window and are the dangerous default, not the safe one.
                RoutingMode = PropRouterModeGG.Routed;
                BookId = "PLAYBACK_ONLY";
                GlobalCopies = 1;
                ExpectedSeats = 6;
                SeatStartBalance = 50000;
                SeatDrawdown = 2500;
                SeatFrozenOffset = 100;
                UseUnrealizedEquity = true;
                RequireHeadroomCoversStop = false;
                AcknowledgeOrphanOrderIds = string.Empty;
                SeatPaused = false;

                RR00 = RR01 = RR02 = RR03 = RR04 = RR05 = 0.0;
                RR06 = RR07 = RR08 = RR09 = RR10 = RR11 = 0.0;
                RR12 = RR13 = RR14 = RR15 = RR16 = RR17 = 0.0;
                RR18 = RR19 = RR20 = RR21 = RR22 = RR23 = 0.0;
            }
            else if (State == State.DataLoaded)
            {
                sessionIterator = new SessionIterator(Bars);

                W00 = RR00 > 0; W01 = RR01 > 0; W02 = RR02 > 0; W03 = RR03 > 0;
                W04 = RR04 > 0; W05 = RR05 > 0; W06 = RR06 > 0; W07 = RR07 > 0;
                W08 = RR08 > 0; W09 = RR09 > 0; W10 = RR10 > 0; W11 = RR11 > 0;
                W12 = RR12 > 0; W13 = RR13 > 0; W14 = RR14 > 0; W15 = RR15 > 0;
                W16 = RR16 > 0; W17 = RR17 > 0; W18 = RR18 > 0; W19 = RR19 > 0;
                W20 = RR20 > 0; W21 = RR21 > 0; W22 = RR22 > 0; W23 = RR23 > 0;
                UseTradeWindow = true;

                tradeWindows = new bool[]
                {
                    W00, W01, W02, W03, W04, W05,
                    W06, W07, W08, W09, W10, W11,
                    W12, W13, W14, W15, W16, W17,
                    W18, W19, W20, W21, W22, W23
                };
                windowRiskRewards = new double[]
                {
                    RR00, RR01, RR02, RR03, RR04, RR05, RR06, RR07,
                    RR08, RR09, RR10, RR11, RR12, RR13, RR14, RR15,
                    RR16, RR17, RR18, RR19, RR20, RR21, RR22, RR23
                };
            }
            else if (State == State.Realtime)
            {
                ResetEntryTimeoutTracking();
                longOrder = null;
                ClearEntrySetupBindings();
                pendingStopPrice = 0;
                entryPrice = 0;
                riskPerTrade = 0;
                pendingRiskReward = 0;
                positionRiskReward = 0;
                ResetExitTracking();
                routerRegistered = false;
                routerLease = Guid.Empty;
                startupInterlocked = false;
                lastRouterHeartbeatUtc = Core.Globals.MinDate;
                lastRouterFailure = string.Empty;
                lastRouterFailureUtc = Core.Globals.MinDate;
                lock (routerStatusSync)
                {
                    routerSeatStatus = SeatStatusGG.Free;
                    strategyPositionFlat = true;
                }
                Print($"=== Strategy entering REALTIME mode (Instance {InstanceId}, signal={EntrySignalName}, version {ScriptVersion}) ===");

                RegisterSeat();
                StartStopFallbackTimer();
            }
            else if (State == State.Terminated)
            {
                StopStopFallbackTimer();
                ReleaseSeat();
            }
        }

        // =====================================================================
        // Router plumbing
        // =====================================================================

        /// <summary>
        /// Both unrouted modes let EVERY enabled window trade on this account. Neither is a dry run.
        /// If all six charts share the same all-window config, an unrouted mode means six copies of
        /// every signal - R=6 on a book sized for R=1.
        ///
        /// Note that a per-chart window split is NOT a workaround: the 24 window R:R values are part
        /// of the book manifest fingerprint, so charts with differing windows cannot register into
        /// the same book and no preview is produced. There is no configuration in which an unrouted
        /// mode yields a meaningful routing preview on the live book. Use Playback with simulation
        /// accounts instead.
        /// </summary>
        private void WarnIfUnrouted()
        {
            if (RoutingMode == PropRouterModeGG.Routed)
                return;

            int enabled = 0;
            if (windowRiskRewards != null)
                foreach (double rr in windowRiskRewards)
                    if (rr > 0) enabled++;

            Print($"[{EntrySignalName}] ⚠️ Routing Mode = {RoutingMode}: this is NOT a dry run. Real orders " +
                  $"will be submitted on account {(Account == null ? "?" : Account.Name)} for all " +
                  $"{enabled} of its enabled windows, unrouted.");
            Print($"[{EntrySignalName}] ⚠️ If every chart in book '{BookId}' has the same windows enabled, " +
                  $"the book is running {enabled}-window copies on all seats, not R={GlobalCopies}. " +
                  $"Giving each chart different windows does NOT help: the window R:R values are part " +
                  $"of the book manifest, so mismatched charts cannot register and produce no preview.");
        }

        private void RegisterSeat()
        {
            WarnIfUnrouted();

            string preflightReason;
            if (!ValidateStartup(out preflightReason))
            {
                startupInterlocked = true;
                Print($"[{EntrySignalName}] ⛔ STARTUP INTERLOCK — {preflightReason}");
                Print($"[{EntrySignalName}] ⛔ No new entries are permitted in ANY routing mode on this chart.");
                if (RoutingMode == PropRouterModeGG.Routed)
                    Print($"[{EntrySignalName}] ⛔ This seat will NOT register, so book '{BookId}' cannot reach " +
                          $"its quorum of {ExpectedSeats} seats. Every other seat will register and seed " +
                          "normally but NO seat in the book will trade until this one is resolved. " +
                          "Re-seeding the peak file does not help - this is an order-state problem.");
                return;
            }

            if (RoutingMode == PropRouterModeGG.Unrouted)
            {
                Print($"[{EntrySignalName}] Routing Mode = Unrouted — no seat registered, no router involvement");
                return;
            }

            string reason;
            routerRegistered = PropRouterGG.Register(BookId, InstanceId, Account.Name,
                SeatStartBalance, SeatDrawdown, SeatFrozenOffset,
                ExpectedSeats, GlobalCopies, BuildRouterConfigKey(),
                out routerLease, out reason);

            if (!routerRegistered)
            {
                routerLease = Guid.Empty;
                Print($"[{EntrySignalName}] ⛔ SEAT REGISTRATION REFUSED — {reason}.");
                Print(RoutingMode == PropRouterModeGG.Routed
                    ? $"[{EntrySignalName}] ⛔ Routed mode fails closed: this instance will not trade."
                    : $"[{EntrySignalName}] ⚠️ UnroutedLogOnly still submits entries, but router previews are unavailable.");
                return;
            }

            // Pause BEFORE the first status publish. Registration alone does not make a
            // seat eligible - StatusAsOf stays MinValue until PublishStatus - so applying the
            // pause first closes the window in which a concurrently-starting instance could
            // compute a decision that still counted this seat. Observed 2026-08-31: the very
            // first decision reported eligible=6/6 with no PAUSED because the flag landed one
            // call too late.
            PublishEquity();
            ApplySeatPause();
            PublishStatus();

            Print($"[{EntrySignalName}] 🔗 seat registered — book={BookId} account={Account.Name} " +
                   $"start={SeatStartBalance:F0} dd={SeatDrawdown:F0} freeze=+{SeatFrozenOffset:F0} " +
                   $"mode={RoutingMode} seats={ExpectedSeats} R={GlobalCopies}");

            string seedReason;
            if (PropRouterGG.IsSeeded(BookId, InstanceId, routerLease, out seedReason))
            {
                Print($"[{EntrySignalName}]    {seedReason}");
            }
            else
            {
                Print($"[{EntrySignalName}] ⛔ PEAK NOT SEEDED — {seedReason}");
                Print($"[{EntrySignalName}] ⛔ This seat will publish state but will NEVER be selected. " +
                      $"Add or correct its row in peaks_{BookId}.csv (the account part before '!' must match " +
                      $"'{Account.Name}'), " +
                      $"then fully restart NinjaTrader so the static book reloads the file.");
            }
        }

        private void ReleaseSeat()
        {
            if (routerRegistered)
            {
                PublishStatus();

                // Account-level Auto Close can flatten externally and disable this strategy
                // before its final strategy-position callback arrives.  At termination the
                // account position plus the account order collection are the authoritative
                // facts: if both are clear, publish Free once more so a stale strategy-side
                // position cannot strand the static reservation in this NT process.
                bool accountFlat = IsAccountFlatNow();
                bool liveStrategyOrder = HasLiveOrderOnAccount(accountFlat);
                bool submissionInFlight;
                lock (entrySetupsSync)
                    submissionInFlight = submittingEntrySetup != null;

                if (accountFlat && !liveStrategyOrder && !submissionInFlight)
                    SetRouterStatus(SeatStatusGG.Free);

                bool holdsExposure;
                lock (routerStatusSync)
                    holdsExposure = routerSeatStatus != SeatStatusGG.Free;

                string reason;
                if (PropRouterGG.Unregister(BookId, InstanceId, routerLease, out reason))
                {
                    Print($"[{EntrySignalName}] router lease released — {reason}");
                }
                else if (holdsExposure)
                {
                    Print($"[{EntrySignalName}] ⚠️ seat retained on shutdown — {reason}.");
                    Print($"[{EntrySignalName}] ⚠️ At termination the account/order snapshots were not " +
                          $"yet proven clear (accountFlat={accountFlat}, liveStrategyOrder={liveStrategyOrder}, " +
                          $"submissionInFlight={submissionInFlight}). " +
                          "NinjaTrader account Auto Close may still be in flight. Verify the broker account is " +
                          "flat with no working strategy orders, then fully restart NinjaTrader before enabling " +
                          "the book again.");
                }
                else
                {
                    ReportRouterFailure("unregister", reason);
                }
                routerRegistered = false;
                routerLease = Guid.Empty;
            }
        }

        protected override void OnAccountItemUpdate(Account account, AccountItem accountItem, double value)
        {
            if (!routerRegistered || account == null || Account == null
                || !string.Equals(account.Name, Account.Name, StringComparison.OrdinalIgnoreCase))
                return;

            AccountItem watched = UseUnrealizedEquity ? AccountItem.NetLiquidation : AccountItem.CashValue;
            if (accountItem != watched)
                return;

            // Preserve every callback high monotonically, but do not use a possibly delayed
            // callback as current equity. Re-read current account state under a separate
            // serialization lock for the headroom snapshot.
            string reason;
            if (!PropRouterGG.ObservePeak(BookId, InstanceId, routerLease, value, out reason))
                ReportRouterFailure("observe peak", reason);
            PublishEquity();
        }

        protected override void OnMarketData(MarketDataEventArgs marketDataUpdate)
        {
            // Exit protection must run in Unrouted mode and while the seat is paused.
            if (marketDataUpdate.MarketDataType == MarketDataType.Last)
            {
                ObserveEntryTrigger(marketDataUpdate.Price);
                ObserveStopTrigger(marketDataUpdate.Price);
            }
            PublishRouterHeartbeat();
        }

        // Also called from the stop-fallback timer, so a seat stays fresh without ticks.
        // Otherwise every seat goes stale during the daily halt, and the first seat to
        // claim the session-open signal caches FAIL_CLOSED for the whole book.
        private void PublishRouterHeartbeat()
        {
            if (State != State.Realtime || !routerRegistered)
                return;

            DateTime now = DateTime.UtcNow;
            if ((now - lastRouterHeartbeatUtc).TotalSeconds < 5.0)
                return;

            lastRouterHeartbeatUtc = now;
            PublishEquity();
            PublishStatus();
        }

        private bool ValidateStartup(out string reason)
        {
            if (MaxGreenRun < 0)
            {
                reason = "MaxGreenRun must be non-negative (0 disables the cap)";
                return false;
            }
            if (EntryExpiryBars < 0)
            {
                reason = "Entry expiry must be non-negative (0 disables it)";
                return false;
            }
            if (Account == null)
            {
                reason = "no account is assigned";
                return false;
            }
            if (string.IsNullOrWhiteSpace(BookId))
            {
                reason = "Book ID is empty";
                return false;
            }
            if (!Enum.IsDefined(typeof(PropRouterModeGG), RoutingMode))
            {
                reason = $"Routing Mode value {(int)RoutingMode} is invalid";
                return false;
            }
            if (GlobalCopies <= 0 || ExpectedSeats <= 0 || ExpectedSeats < GlobalCopies)
            {
                reason = $"Expected seats ({ExpectedSeats}) is smaller than R ({GlobalCopies})";
                return false;
            }
            if (InstanceId < 1 || InstanceId > ExpectedSeats)
            {
                reason = $"Instance ID {InstanceId} is outside the required 1..{ExpectedSeats} range";
                return false;
            }
            if (SeatStartBalance <= 0 || double.IsNaN(SeatStartBalance) || double.IsInfinity(SeatStartBalance)
                || SeatDrawdown <= 0 || double.IsNaN(SeatDrawdown) || double.IsInfinity(SeatDrawdown)
                || SeatFrozenOffset < 0 || double.IsNaN(SeatFrozenOffset) || double.IsInfinity(SeatFrozenOffset)
                || ExitOffset < 0)
            {
                reason = "seat start balance/drawdown/frozen offset or exit offset is invalid";
                return false;
            }
            if (windowRiskRewards == null || windowRiskRewards.Length != 24)
            {
                reason = "the 24-value window R:R configuration is unavailable";
                return false;
            }
            for (int i = 0; i < windowRiskRewards.Length; i++)
            {
                double rr = windowRiskRewards[i];
                if (rr < 0 || double.IsNaN(rr) || double.IsInfinity(rr))
                {
                    reason = $"window R:R at hour {i:00} is invalid";
                    return false;
                }
            }
            if (Instrument == null || Instrument.MasterInstrument == null
                || BarsPeriod == null || Bars == null || Bars.TradingHours == null
                || TickSize <= 0 || double.IsNaN(TickSize) || double.IsInfinity(TickSize)
                || Instrument.MasterInstrument.PointValue <= 0
                || double.IsNaN(Instrument.MasterInstrument.PointValue)
                || double.IsInfinity(Instrument.MasterInstrument.PointValue))
            {
                reason = "instrument, bars, Trading Hours, tick size or point value is unavailable/invalid";
                return false;
            }
            if (EntryQuantity != 1)
            {
                reason = $"entry quantity is {EntryQuantity}; this version is interlocked to one contract " +
                         "until multi-contract partial-fill handling is implemented and tested";
                return false;
            }
            if (PositionAccount != null && PositionAccount.MarketPosition != MarketPosition.Flat)
            {
                reason = $"account position is {PositionAccount.MarketPosition}; this strategy cannot adopt " +
                         "or safely reconstruct an existing position";
                return false;
            }

            try
            {
                List<string> usedAcks = new List<string>();

                lock (Account.Orders)
                {
                    foreach (Order order in Account.Orders)
                    {
                        if (order == null || order.Instrument == null || Instrument == null)
                            continue;
                        if (!string.Equals(order.Instrument.FullName, Instrument.FullName,
                                StringComparison.OrdinalIgnoreCase))
                            continue;
                        if (!IsOurSignalName(order.Name) || !IsActiveOrder(order))
                            continue;

                        bool ambiguous = IsAmbiguousOrderState(order.OrderState);
                        bool flat = PositionAccount == null
                            || PositionAccount.MarketPosition == MarketPosition.Flat;

                        if (ambiguous && flat && IsOrphanAcknowledged(order))
                        {
                            usedAcks.Add(OrphanKey(order));
                            Print($"[{EntrySignalName}] ACKNOWLEDGED ORPHAN - ignoring '{order.Name}' " +
                                  $"id={OrphanKey(order)} state={order.OrderState} qty={order.Quantity} " +
                                  $"filled={order.Filled} from {order.Time}. You have asserted this specific " +
                                  "order is not live at the broker.");
                            continue;
                        }

                        // Persist the id BEFORE returning. The Output window is volatile, and
                        // without the id the only remaining option would be deleting
                        // NinjaTrader's database - which destroys all order and trade history.
                        string recordPath = PropRouterGG.RecordBlockedOrder(
                            BookId, InstanceId, Account.Name, order.Name, OrphanKey(order),
                            order.OrderState.ToString(), order.Quantity, order.Filled, order.Time);

                        reason = $"existing non-terminal order '{order.Name}' ({order.OrderState}) " +
                                 $"id={OrphanKey(order)} qty {order.Quantity} filled {order.Filled} " +
                                 $"from {order.Time}; restart/adoption is not implemented";

                        if (!string.IsNullOrEmpty(recordPath))
                            reason += $". This id is saved in {recordPath}, so it survives the " +
                                      "Output window";
                        else
                            reason += ". WARNING: the order id could not be saved to the PropRouterGG audit " +
                                      "file. Copy the id from this message before closing the Output window";

                        if (ambiguous)
                            reason += ". State Unknown usually means NinjaTrader could not reconcile a record " +
                                      "left by a crashed session; it cannot be cancelled because the order no " +
                                      "longer exists, and it does NOT clear on restart. If the broker confirms " +
                                      $"nothing is live, paste id={OrphanKey(order)} into 'Acknowledged orphan " +
                                      "order IDs' on THIS chart and LEAVE IT THERE - it names this one dead " +
                                      "order, so a future orphan still blocks";
                        else if (!flat)
                            reason += ". The account also holds a position, so this is real exposure";

                        return false;
                    }
                }

                ReportStaleAcknowledgements(usedAcks);
            }
            catch (Exception ex)
            {
                reason = $"could not verify existing account orders: {ex.Message}";
                return false;
            }

            reason = "ok";
            return true;
        }

        /// <summary>Authoritative broker check: does this account hold any live order of ours?</summary>
        private bool HasLiveOrderOnAccount()
        {
            return HasLiveOrderOnAccount(IsFlatEverywhere());
        }

        /// <summary>
        /// The acknowledged-orphan exception is deliberately identical to startup: only an
        /// exact-id match in ambiguous Unknown state, and only when the supplied authoritative
        /// position view is flat. Every other active-looking order keeps the seat reserved.
        /// </summary>
        private bool HasLiveOrderOnAccount(bool flatForOrphanAcknowledgement)
        {
            try
            {
                if (Account == null || Instrument == null)
                    return true;    // cannot prove absence - assume yes and stay reserved

                lock (Account.Orders)
                {
                    foreach (Order order in Account.Orders)
                    {
                        if (order == null || order.Instrument == null)
                            continue;
                        if (!string.Equals(order.Instrument.FullName, Instrument.FullName,
                                StringComparison.OrdinalIgnoreCase))
                            continue;
                        if (!IsOurSignalName(order.Name) || !IsActiveOrder(order))
                            continue;

                        if (flatForOrphanAcknowledgement
                            && IsAmbiguousOrderState(order.OrderState)
                            && IsOrphanAcknowledged(order))
                            continue;

                        return true;
                    }
                }
                return false;
            }
            catch { return true; }
        }

        /// <summary>
        /// A Pending reservation that no broker order backs would otherwise hold a slot
        /// forever: the router subtracts every Pending seat from R, so at R=1 one stuck
        /// seat silently halts the WHOLE book. A null or throwing submission leaves exactly
        /// that state. Release it only once the broker proves nothing exists - flat account,
        /// no live order of ours, no submission in flight - and only after a grace period.
        /// </summary>
        private void TryReconcileStuckPending()
        {
            if (!routerRegistered)
                return;

            bool inFlight;
            lock (entrySetupsSync)
                inFlight = submittingEntrySetup != null;

            SeatStatusGG status;
            lock (routerStatusSync)
                status = routerSeatStatus;

            bool positionOpen = (PositionAccount != null
                    && PositionAccount.MarketPosition != MarketPosition.Flat)
                || (Position != null && Position.MarketPosition != MarketPosition.Flat);

            if (inFlight || status == SeatStatusGG.Free || positionOpen
                || IsActiveOrder(longOrder) || HasActiveExitOrders()
                || HasLiveOrderOnAccount())
            {
                pendingWithoutOrderSince = Core.Globals.MinDate;
                return;
            }

            if (pendingWithoutOrderSince == Core.Globals.MinDate)
            {
                pendingWithoutOrderSince = DateTime.UtcNow;
                Print($"[{EntrySignalName}] ⚠️ seat is {status} but the account and strategy are both " +
                      "flat with no live order of ours; will release the reservation if this persists");
                return;
            }

            if ((DateTime.UtcNow - pendingWithoutOrderSince).TotalSeconds < 30.0)
                return;

            Print($"[{EntrySignalName}] ⚠️ releasing an unbacked {status} reservation to Free. " +
                  "Broker state says flat with no live order, so the seat is available again.");
            lock (routerStatusSync)
                strategyPositionFlat = true;    // repair the cached flag the latch depends on
            SetRouterStatus(SeatStatusGG.Free);
            pendingWithoutOrderSince = Core.Globals.MinDate;
        }

        private bool IsOurSignalName(string name)
        {
            // Block adoption under a changed InstanceId too: an old broker-held order
            // from any instance of this strategy family must be resolved first.
            if (string.IsNullOrEmpty(name))
                return false;
            // GG ONLY (gg_sync.py): GG order names carry a GG_ prefix. Strip it so
            // both prefixed names and pre-prefix leftovers count as ours.
            if (name.StartsWith("GG_", StringComparison.Ordinal))
                name = name.Substring(3);
            return name.StartsWith("Long1_", StringComparison.Ordinal)
                || name.StartsWith("StopLimit_", StringComparison.Ordinal)
                || name.StartsWith("RR_Limit_", StringComparison.Ordinal)
                || name.StartsWith("DailyFlatten_", StringComparison.Ordinal)
                || name.StartsWith("InvalidStopExit_", StringComparison.Ordinal)
                || name.StartsWith("StopTimeoutExit_", StringComparison.Ordinal)
                || name.StartsWith("StopMarket_", StringComparison.Ordinal)
                || name.StartsWith("StopRejectExit_", StringComparison.Ordinal);
        }

        private string BuildRouterConfigKey()
        {
            StringBuilder sb = new StringBuilder();
            sb.Append("router-v2");
            sb.Append("|instrument=").Append(Instrument == null ? "?" : Instrument.FullName);
            sb.Append("|bars=").Append(BarsPeriod == null ? "?" : BarsPeriod.ToString());
            sb.Append("|hours=").Append(Bars == null || Bars.TradingHours == null ? "?" : Bars.TradingHours.Name);
            sb.Append("|calculate=").Append(Calculate);
            sb.Append("|routing_mode=").Append(RoutingMode);
            sb.Append("|quantity=").Append(EntryQuantity);
            sb.Append("|exit_offset=").Append(ExitOffset);
            // Keep the legacy manifest identical when disabled. An enabled cap
            // must agree across the entire book before any seat can claim signals.
            if (MaxGreenRun > 0)
                sb.Append("|max_green_run=").Append(MaxGreenRun.ToString(CultureInfo.InvariantCulture));
            if (EntryExpiryBars > 0)
                sb.Append("|entry_expiry_bars=").Append(EntryExpiryBars.ToString(CultureInfo.InvariantCulture));
            sb.Append("|frozen_offset=").Append(SeatFrozenOffset.ToString("R", CultureInfo.InvariantCulture));
            sb.Append("|unrealized_equity=").Append(UseUnrealizedEquity);
            sb.Append("|mae=30");
            sb.Append("|require_stop_cover=").Append(RequireHeadroomCoversStop);
            sb.Append("|rr=");
            if (windowRiskRewards != null)
            {
                for (int i = 0; i < windowRiskRewards.Length; i++)
                {
                    if (i > 0) sb.Append(';');
                    sb.Append(windowRiskRewards[i].ToString("R", CultureInfo.InvariantCulture));
                }
            }
            return sb.ToString();
        }

        private bool IsAccountConnected()
        {
            try
            {
                return Account != null
                    && Account.Connection != null
                    && Account.Connection.Status == ConnectionStatus.Connected;
            }
            catch { return false; }
        }

        private bool IsRouterConnectedAndHealthy()
        {
            return !startupInterlocked && IsAccountConnected();
        }

        private double GetMaeLimit()
        {
            double sodCash = double.NaN;
            try
            {
                sodCash = Account.Get(AccountItem.SodCashValue, Currency.UsDollar);
            }
            catch (Exception ex)
            {
                ReportRouterFailure("read start-of-day cash; using plan drawdown", ex.Message);
            }
            return PropRouterGG.MaeLimit(SeatStartBalance, SeatDrawdown, sodCash);
        }

        private void PublishEquity()
        {
            if (!routerRegistered || Account == null)
                return;

            lock (routerEquitySync)
            {
                if (!routerRegistered || Account == null)
                    return;

                try
                {
                    double equity = UseUnrealizedEquity
                        ? Account.Get(AccountItem.NetLiquidation, Currency.UsDollar)
                        : Account.Get(AccountItem.CashValue, Currency.UsDollar);

                    string reason;
                    if (!PropRouterGG.PublishEquity(BookId, InstanceId, routerLease,
                            equity, IsRouterConnectedAndHealthy(), out reason, GetMaeLimit()))
                        ReportRouterFailure("publish equity", reason);
                }
                catch (Exception ex)
                {
                    Print($"[{EntrySignalName}] ⛔ failed to read account equity: {ex.Message}");
                }
            }
        }

        /// <summary>
        /// Reads flatness from BOTH position views live, rather than trusting the cached
        /// strategyPositionFlat flag. That flag is only ever set by OnPositionUpdate, so if
        /// that callback does not land as expected the seat latches InPosition forever and
        /// silently removes itself from allocation. Observed repeatedly after a take-profit
        /// exit, where the protective stop is mid-cancel when the fill callback arrives.
        /// </summary>
        private bool IsFlatEverywhere()
        {
            try
            {
                bool strategyFlat = Position == null
                    || Position.MarketPosition == MarketPosition.Flat;
                bool accountFlat = PositionAccount == null
                    || PositionAccount.MarketPosition == MarketPosition.Flat;
                return strategyFlat && accountFlat;
            }
            catch { return false; }     // cannot prove flat - stay reserved
        }

        /// <summary>
        /// Account-only flatness is used only during termination reconciliation.  An external
        /// account flatten can make the strategy Position stale, but it cannot leave the
        /// account PositionAccount non-flat once the execution has completed.
        /// </summary>
        private bool IsAccountFlatNow()
        {
            try
            {
                return PositionAccount == null
                    || PositionAccount.MarketPosition == MarketPosition.Flat;
            }
            catch { return false; }     // cannot prove flat - retain the reservation
        }

        /// <summary>
        /// Pushes the operator's pause flag to the router. Kept separate from status so a
        /// paused seat still publishes equity and status and therefore still satisfies
        /// quorum - pausing removes a seat from selection, it does not remove it from the book.
        /// </summary>
        private void ApplySeatPause()
        {
            if (!routerRegistered)
                return;

            string reason;
            if (!PropRouterGG.SetPaused(BookId, InstanceId, routerLease, SeatPaused, out reason))
            {
                ReportRouterFailure("set paused", reason);
                return;
            }

            if (SeatPaused && !pausedAnnounced)
            {
                Print($"[{EntrySignalName}] ⏸ SEAT PAUSED — {Account.Name} will not receive new " +
                      "allocations. It still manages any open position, and still counts toward " +
                      "quorum so the rest of the book keeps trading.");
                pausedAnnounced = true;
            }
            else if (!SeatPaused && pausedAnnounced)
            {
                Print($"[{EntrySignalName}] ▶ seat resumed — {Account.Name} is competing again.");
                pausedAnnounced = false;
            }
        }

        private void PublishStatus()
        {
            if (!routerRegistered)
                return;

            lock (routerStatusSync)
            {
                // Account truth may conservatively upgrade a seat, including after a
                // manual/external fill. Heartbeats never infer Free and therefore cannot
                // erase a Pending/InPosition reservation with a stale snapshot.
                if (!IsFlatEverywhere())
                    routerSeatStatus = SeatStatusGG.InPosition;
                else if (routerSeatStatus == SeatStatusGG.InPosition && !HasActiveExitOrders())
                    routerSeatStatus = SeatStatusGG.Free;
                PublishStatusLocked();
            }
        }

        private void SetRouterStatus(SeatStatusGG status)
        {
            lock (routerStatusSync)
            {
                routerSeatStatus = status;
                PublishStatusLocked();
            }
        }

        private void PublishStatusLocked()
        {
            if (!routerRegistered)
                return;

            string reason;
            if (!PropRouterGG.PublishStatus(BookId, InstanceId, routerLease,
                    routerSeatStatus, IsRouterConnectedAndHealthy(), out reason))
                ReportRouterFailure("publish status", reason);
        }

        private void ApplyEntryOrderStatus(OrderState state)
        {
            lock (routerStatusSync)
            {
                // Never let a delayed order callback downgrade a confirmed fill.
                if (routerSeatStatus != SeatStatusGG.InPosition)
                {
                    if (state == OrderState.Cancelled || state == OrderState.Rejected)
                        routerSeatStatus = IsEntryTimeoutCancellationPending()
                            ? SeatStatusGG.Pending
                            : PositionAccount != null
                            && PositionAccount.MarketPosition != MarketPosition.Flat
                            ? SeatStatusGG.InPosition : SeatStatusGG.Free;
                    else if (state == OrderState.Filled || IsActiveOrderState(state))
                        routerSeatStatus = SeatStatusGG.Pending;
                }
                PublishStatusLocked();
            }
        }

        private void RefreshFlatRouterStatus()
        {
            lock (routerStatusSync)
            {
                if (!IsFlatEverywhere())
                    routerSeatStatus = SeatStatusGG.InPosition;
                else if (routerSeatStatus != SeatStatusGG.Pending)
                    routerSeatStatus = HasActiveExitOrders()
                        ? SeatStatusGG.InPosition : SeatStatusGG.Free;

                PublishStatusLocked();
            }
        }

        private void ReportRouterFailure(string operation, string reason)
        {
            string message = operation + ": " + (string.IsNullOrWhiteSpace(reason) ? "unknown failure" : reason);
            DateTime now = DateTime.UtcNow;
            if (!string.Equals(message, lastRouterFailure, StringComparison.Ordinal)
                || (now - lastRouterFailureUtc).TotalSeconds >= 30.0)
            {
                Print($"[{EntrySignalName}] ⛔ ROUTER FAILURE — {message}");
                lastRouterFailure = message;
                lastRouterFailureUtc = now;
            }
        }

        /// <summary>
        /// The routing gate. Returns true if this instance may submit the entry.
        /// Must be called only AFTER every local disqualifier (green-run, window, R:R, gap, MAE) has passed —
        /// a seat that would refuse the trade anyway must never consume an allocation slot.
        /// </summary>
        private bool MayEnter(double plannedLoss)
        {
            if (startupInterlocked)
                return false;

            if (RoutingMode == PropRouterModeGG.Unrouted)
                return true;

            PublishEquity();
            PublishStatus();

            double requiredHeadroom = RequireHeadroomCoversStop ? plannedLoss : 0.0;

            if (RoutingMode == PropRouterModeGG.UnroutedLogOnly)
            {
                if (!routerRegistered)
                {
                    Print($"[{Time[0]}] [{EntrySignalName}] ⚠️ log-only router preview unavailable; " +
                          "ENTRY STILL SUBMITTED because this mode is unrouted");
                    return true;
                }
                Print($"[{Time[0]}] [{EntrySignalName}] 👁 log-only, ENTRY STILL SUBMITTED — " +
                      PropRouterGG.Preview(BookId, InstanceId, routerLease, GlobalCopies, requiredHeadroom, plannedLoss));
                return true;
            }

            // Routed. Fail closed: an unregistered seat never trades.
            if (!routerRegistered)
            {
                Print($"[{Time[0]}] [{EntrySignalName}] ⛔ router not registered → standing down");
                return false;
            }

            string reason;
            bool granted;
            lock (routerStatusSync)
            {
                granted = PropRouterGG.TryClaim(BookId, InstanceId, routerLease,
                    Time[0], GlobalCopies, requiredHeadroom, out reason, plannedLoss);
                if (granted)
                {
                    // TryClaim atomically marks the router seat Pending. Mirror that
                    // state before releasing the local lock so no heartbeat can
                    // publish an older Free state into the reservation window.
                    routerSeatStatus = SeatStatusGG.Pending;
                    PublishStatusLocked();
                }
            }

            Print($"[{Time[0]}] [{EntrySignalName}] {(granted ? "✅ routed here" : "↪ not routed here")} — {reason}");
            return granted;
        }



        private void ResetEntryTimeoutTracking()
        {
            lock (exitOrdersSync)
            {
                entryTimeoutOrder = null;
                entryTriggeredAt = Core.Globals.MinDate;
                entryTimeoutCancelRequested = false;
                lastEntryTimeoutCancelAttempt = Core.Globals.MinDate;
                entryTimeoutExecuted = 0;
            }
        }

        private void TrackEntryTimeoutOrder(Order order, OrderState state, int filled, int quantity)
        {
            lock (exitOrdersSync)
            {
                if (entryTimeoutOrder != order)
                {
                    // Ignore late terminal callbacks for an older entry. A new
                    // live Order object starts a new watch; repricing the same
                    // object preserves its original trigger and deadline.
                    if (Order.IsTerminalState(state))
                        return;
                    ResetEntryTimeoutTracking();
                    entryTimeoutOrder = order;
                }
                if (filled > 0 && filled < quantity && entryTriggeredAt == Core.Globals.MinDate)
                    entryTriggeredAt = Core.Globals.Now;
            }
        }

        private void RecordEntryTimeoutExecution(Execution execution, int quantity)
        {
            if (execution == null || execution.Order == null || quantity <= 0)
                return;
            lock (exitOrdersSync)
                if (execution.Order == entryTimeoutOrder)
                    entryTimeoutExecuted += quantity;
        }

        private void ObserveEntryTrigger(double lastPrice)
        {
            if (State != State.Realtime || lastPrice <= 0)
                return;
            lock (exitOrdersSync)
            {
                Order order = entryTimeoutOrder;
                // Only an order the broker has acknowledged can trigger. A price at the
                // level while the order is still in flight usually means the broker will
                // reject it (2026-11-13), not that it triggered.
                if (order == null || Order.IsTerminalState(order.OrderState)
                    || order.OrderState == OrderState.Initialized || order.OrderState == OrderState.Submitted
                    || order.OrderType != OrderType.StopLimit || order.OrderAction != OrderAction.Buy
                    || order.StopPrice <= 0 || lastPrice < order.StopPrice
                    || entryTriggeredAt != Core.Globals.MinDate)
                    return;
                entryTriggeredAt = Core.Globals.Now;
                Print($"[{entryTriggeredAt}] [{EntrySignalName}] Buy stop price reached at {lastPrice}; "
                    + "unfilled entry quantity will be cancelled after 25 minutes");
            }
        }

        private bool IsEntryTimeoutSettled()
        {
            return entryTimeoutOrder == null || (Order.IsTerminalState(entryTimeoutOrder.OrderState)
                && entryTimeoutOrder.Filled <= entryTimeoutExecuted);
        }

        private bool IsEntryTimeoutCancellationPending()
        {
            lock (exitOrdersSync)
                return entryTimeoutCancelRequested && !IsEntryTimeoutSettled();
        }

        private void CheckEntryTimeout()
        {
            if (State != State.Realtime)
                return;
            Order order;
            DateTime now = Core.Globals.Now;
            lock (exitOrdersSync)
            {
                order = entryTimeoutOrder;
                if (order == null)
                    return;
                if (Order.IsTerminalState(order.OrderState))
                {
                    // Let executions that raced the cancel reach position/stop
                    // management before allowing another entry.
                    if (IsEntryTimeoutSettled())
                        ResetEntryTimeoutTracking();
                    return;
                }
                if (entryTriggeredAt == Core.Globals.MinDate || (now - entryTriggeredAt).TotalMinutes < 25)
                    return;
                if (!entryTimeoutCancelRequested)
                {
                    entryTimeoutCancelRequested = true;
                    Print($"[{now}] [{EntrySignalName}] Entry timeout after 25 minutes: cancelling "
                        + $"unfilled buy quantity={Math.Max(0, order.Quantity - order.Filled)}");
                }
                if (order.OrderState == OrderState.CancelPending || order.OrderState == OrderState.CancelSubmitted
                    || (now - lastEntryTimeoutCancelAttempt).TotalSeconds < 1)
                    return;
                lastEntryTimeoutCancelAttempt = now;
            }
            try { CancelOrder(order); }
            catch (Exception ex)
            {
                Print($"[{now}] [{EntrySignalName}] Entry timeout cancellation failed: {ex.Message}; will retry");
            }
        }

        private void StartStopFallbackTimer()
        {
            stopFallbackTimer = new System.Timers.Timer(500);
            stopFallbackTimer.Elapsed += OnStopFallbackTimer;
            stopFallbackTimer.Start();
        }

        private void StopStopFallbackTimer()
        {
            if (stopFallbackTimer == null)
                return;
            stopFallbackTimer.Stop();
            stopFallbackTimer.Elapsed -= OnStopFallbackTimer;
            stopFallbackTimer.Dispose();
            stopFallbackTimer = null;
        }

        private void OnStopFallbackTimer(object sender, System.Timers.ElapsedEventArgs e)
        {
            if (State != State.Realtime
                || System.Threading.Interlocked.Exchange(ref stopFallbackTimerQueued, 1) != 0)
                return;
            try
            {
                TriggerCustomEvent(o =>
                {
                    try
                    {
                        CheckStopFallback();
                        CheckEntryTimeout();
                        PublishRouterHeartbeat();
                    }
                    finally { System.Threading.Interlocked.Exchange(ref stopFallbackTimerQueued, 0); }
                }, null);
            }
            catch (Exception ex)
            {
                System.Threading.Interlocked.Exchange(ref stopFallbackTimerQueued, 0);
                if (State == State.Realtime)
                    Print($"[{EntrySignalName}] Stop timeout timer error: {ex.Message}");
            }
        }

        private void ObserveStopTrigger(double lastPrice)
        {
            if (State != State.Realtime || lastPrice <= 0)
                return;
            lock (exitOrdersSync)
            {
                if (stopTriggeredAt != Core.Globals.MinDate || stopFallbackRequested)
                    return;
                foreach (Order order in stopOrders)
                {
                    if (order != null && !Order.IsTerminalState(order.OrderState)
                        && order.OrderType == OrderType.StopLimit && order.OrderAction == OrderAction.Sell
                        && order.StopPrice > 0 && lastPrice <= order.StopPrice)
                    {
                        stopTriggeredAt = Core.Globals.Now;
                        Report($"[{stopTriggeredAt}] [{EntrySignalName}] Stop price reached at {lastPrice}; "
                            + "unfilled stop quantity will exit at market after 60 seconds", LogLevel.Warning);
                        return;
                    }
                }
            }
        }

        private bool IsStopFallbackActive()
        {
            lock (exitOrdersSync)
                // A stopped-out partial entry can be flat while its unfilled buy
                // remainder is still live. Keep bar logic from resetting its clock.
                return stopFallbackRequested || (stopTriggeredAt != Core.Globals.MinDate
                    && Position.MarketPosition == MarketPosition.Flat
                    && !IsStopFallbackOrderSettled(stopFallbackEntryOrder));
        }

        private void ResetStopFallback()
        {
            lock (exitOrdersSync)
            {
                stopTriggeredAt = Core.Globals.MinDate;
                stopFallbackRequested = false;
                stopFallbackSubmitting = false;
                lastStopFallbackAttempt = Core.Globals.MinDate;
                stopFallbackOrder = null;
                stopFallbackEntryOrder = null;
                stopFallbackExecutions.Clear();
                stopFallbackFailures = 0;
                lastFailedStopFallbackOrder = null;
                accountClosedSeenAt = Core.Globals.MinDate;
            }
        }

        private void RecordStopFallbackExecution(Execution execution, int quantity)
        {
            if (execution == null || execution.Order == null || quantity <= 0)
                return;
            Order order = execution.Order;
            if (order.Name != EntrySignalName && order.Name != StopLossSignalName
                && order.Name != TakeProfitName && order.Name != StopFallbackName)
                return;
            lock (exitOrdersSync)
            {
                int executed;
                stopFallbackExecutions.TryGetValue(order, out executed);
                stopFallbackExecutions[order] = executed + quantity;
                if (order.Name == StopFallbackName && order.OrderState == OrderState.Filled
                    && executed + quantity >= order.Filled)
                    stopFallbackOrder = null;
            }
        }

        private bool IsStopFallbackOrderSettled(Order order)
        {
            if (order == null)
                return true;
            int executed;
            stopFallbackExecutions.TryGetValue(order, out executed);
            // A terminal order update can precede its execution callback. Wait for
            // that callback so Position.Quantity includes fills during cancellation.
            return Order.IsTerminalState(order.OrderState) && order.Filled <= executed;
        }

        private void CancelForStopFallback(Order order)
        {
            if (order == null || Order.IsTerminalState(order.OrderState)
                || order.OrderState == OrderState.CancelPending || order.OrderState == OrderState.CancelSubmitted)
                return;
            try { CancelOrder(order); }
            catch (Exception ex)
            {
                Print($"[{Core.Globals.Now}] [{EntrySignalName}] Stop timeout cancellation failed "
                    + $"for {order.Name}: {ex.Message}; will retry");
            }
        }

        private void CheckStopFallback()
        {
            if (State != State.Realtime)
                return;
            lock (exitOrdersSync)
                if (exitsHalted)
                    return;

            Order[] stops;
            Order[] targets;
            Order entry;
            DateTime now = Core.Globals.Now; // Follows Playback time as well as live time.
            lock (exitOrdersSync)
            {
                if (stopTriggeredAt == Core.Globals.MinDate && !stopFallbackRequested)
                    return;
                if (!stopFallbackRequested)
                {
                    if (Position.MarketPosition == MarketPosition.Flat
                        && IsStopFallbackOrderSettled(stopFallbackEntryOrder))
                    {
                        stopTriggeredAt = Core.Globals.MinDate;
                        return;
                    }
                    if ((now - stopTriggeredAt).TotalSeconds < 60)
                        return;
                    stopFallbackRequested = true;
                    Report($"[{now}] [{EntrySignalName}] Stop timeout: cancelling entry/stop/target orders "
                        + "before selling the remaining position at market", LogLevel.Warning);
                }
                stops = stopOrders.ToArray();
                targets = takeProfitOrders.ToArray();
                entry = stopFallbackEntryOrder;
            }

            // Decide about an outside close BEFORE cancelling anything. On 2026-11-12 this
            // check ran after the stop was cancelled, misread a long account as flat, and
            // halted: the long was left with no stop for two hours. Now only a proven,
            // persistent outside close halts; anything less proceeds to the market exit.
            if (Position.MarketPosition == MarketPosition.Long)
            {
                string accountDetail;
                bool closedOutside = AccountClosedOutsideStrategy(out accountDetail);
                lock (exitOrdersSync)
                {
                    if (!closedOutside)
                        accountClosedSeenAt = Core.Globals.MinDate;
                    else if (accountClosedSeenAt == Core.Globals.MinDate)
                    {
                        accountClosedSeenAt = now;
                        Report($"[{now}] [{EntrySignalName}] Stop timeout: account appears closed outside this "
                            + $"strategy ({accountDetail}); re-checking for {AccountClosedConfirmSeconds} s "
                            + "before deciding", LogLevel.Warning);
                        return;
                    }
                    else if ((now - accountClosedSeenAt).TotalSeconds < AccountClosedConfirmSeconds)
                        return;
                }
                if (closedOutside)
                {
                    // Proven flat: our resting exits could only open a short now.
                    CancelForStopFallback(entry);
                    foreach (Order order in stops)
                        CancelForStopFallback(order);
                    foreach (Order order in targets)
                        CancelForStopFallback(order);
                    HaltExits("stop-timeout fallback stopped: the position was closed outside this strategy ("
                        + accountDetail + "); selling now would open a short");
                    return;
                }
            }

            // Never hold our tracking lock over a managed-order API call; it can
            // synchronously re-enter OnOrderUpdate/OnExecutionUpdate.
            CancelForStopFallback(entry);
            foreach (Order order in stops)
                CancelForStopFallback(order);
            foreach (Order order in targets)
                CancelForStopFallback(order);

            int remaining;
            string haltReason = null;
            lock (exitOrdersSync)
            {
                if (!IsStopFallbackOrderSettled(stopFallbackEntryOrder))
                    return;
                foreach (Order order in stopOrders)
                    if (!IsStopFallbackOrderSettled(order))
                        return;
                foreach (Order order in takeProfitOrders)
                    if (!IsStopFallbackOrderSettled(order))
                        return;
                if (stopFallbackSubmitting || (stopFallbackOrder != null
                    && (!IsStopFallbackOrderSettled(stopFallbackOrder)
                        || stopFallbackOrder.OrderState == OrderState.Filled)))
                    return;
                if (Position.MarketPosition == MarketPosition.Flat)
                {
                    ResetStopFallback();
                    return;
                }
                if (Position.MarketPosition != MarketPosition.Long || Position.Quantity <= 0
                    || (now - lastStopFallbackAttempt).TotalSeconds < 1)
                    return;
                // Reaching here with a previous exit means it ended unfilled
                // (rejected or cancelled); count each such order once.
                if (stopFallbackOrder != null && !ReferenceEquals(stopFallbackOrder, lastFailedStopFallbackOrder))
                {
                    lastFailedStopFallbackOrder = stopFallbackOrder;
                    stopFallbackFailures++;
                }
                if (stopFallbackFailures >= MaxStopFallbackFailures)
                    haltReason = stopFallbackFailures + " market exits in a row ended without a fill";
                remaining = Position.Quantity;
                if (haltReason == null)
                {
                    stopFallbackSubmitting = true;
                    lastStopFallbackAttempt = now;
                }
            }
            if (haltReason != null)
            {
                HaltExits("stop-timeout fallback stopped: " + haltReason);
                return;
            }

            try
            {
                Order submitted = ExitLong(0, remaining, StopFallbackName, EntrySignalName);
                lock (exitOrdersSync)
                {
                    if (submitted != null && !Order.IsTerminalState(submitted.OrderState))
                        stopFallbackOrder = submitted;
                    if (submitted == null)
                        stopFallbackFailures++;
                }
                Report($"[{now}] [{EntrySignalName}] Stop timeout market exit quantity={remaining}: "
                    + (submitted == null ? "API returned no order; will retry" : submitted.OrderState.ToString()),
                    LogLevel.Warning);
            }
            catch (Exception ex)
            {
                lock (exitOrdersSync)
                    stopFallbackFailures++;
                Report($"[{now}] [{EntrySignalName}] Stop timeout market exit failed: {ex.Message}; will retry",
                    LogLevel.Warning);
            }
            finally
            {
                lock (exitOrdersSync)
                    stopFallbackSubmitting = false;
            }
        }

        private const int AccountClosedConfirmSeconds = 3;
        private DateTime accountClosedSeenAt = Core.Globals.MinDate;

        // NinjaTrader never credits a broker-side close (an PropFirm liquidation, a flatten
        // from another platform) to the strategy, so the strategy can still read Long
        // after the account is flat. Any sell sent then would OPEN a short position.
        //
        // True only when the outside close is PROVEN: the account connection is up and
        // two independent reads (PositionAccount and the account's own position list)
        // both succeed and both show less than the strategy's long. A missing, failed or
        // conflicting read is NOT proof. On 2026-11-12 PositionAccount read "Flat 0"
        // while the account was long 1, and that single read left a long unprotected.
        private bool AccountClosedOutsideStrategy(out string detail)
        {
            int strategyQuantity = Position.Quantity;
            if (Position.MarketPosition != MarketPosition.Long)
            {
                detail = $"strategy reads {Position.MarketPosition} {strategyQuantity}";
                return false;
            }

            MarketPosition propertySide, listSide;
            int propertyQuantity, listQuantity;
            string propertyText, listText;
            bool propertyRead = TryReadPositionAccount(out propertySide, out propertyQuantity, out propertyText);
            bool listRead = TryReadAccountPositionList(out listSide, out listQuantity, out listText);
            bool connected = IsAccountConnected();
            detail = $"strategy reads Long {strategyQuantity}; PositionAccount {propertyText}; "
                + $"account list {listText}; connected={connected}";
            if (!propertyRead || !listRead || !connected)
                return false;
            return (propertySide != MarketPosition.Long || propertyQuantity < strategyQuantity)
                && (listSide != MarketPosition.Long || listQuantity < strategyQuantity);
        }

        private bool TryReadPositionAccount(out MarketPosition side, out int quantity, out string text)
        {
            side = MarketPosition.Flat;
            quantity = 0;
            try
            {
                if (PositionAccount == null)
                {
                    text = "unavailable";
                    return false;
                }
                side = PositionAccount.MarketPosition;
                quantity = PositionAccount.Quantity;
                text = $"{side} {quantity}";
                return true;
            }
            catch (Exception ex)
            {
                text = "unreadable (" + ex.Message + ")";
                return false;
            }
        }

        // The account's position list is what the Positions tab shows. No entry for
        // this instrument means flat.
        private bool TryReadAccountPositionList(out MarketPosition side, out int quantity, out string text)
        {
            side = MarketPosition.Flat;
            quantity = 0;
            try
            {
                Account account = Account;
                if (account == null || account.Positions == null || Instrument == null)
                {
                    text = "unavailable";
                    return false;
                }
                string name = Instrument.FullName;
                lock (account.Positions)
                    foreach (NinjaTrader.Cbi.Position position in account.Positions)
                        if (position != null && position.Instrument != null
                            && position.Instrument.FullName == name)
                        {
                            side = position.MarketPosition;
                            quantity = position.Quantity;
                            break;
                        }
                text = $"{side} {quantity}";
                return true;
            }
            catch (Exception ex)
            {
                text = "unreadable (" + ex.Message + ")";
                return false;
            }
        }

        // Output window AND NinjaTrader's log (Log tab and the log files), so exit-safety
        // events can be reconstructed from the log folder afterwards.
        private void Report(string message, LogLevel level)
        {
            Print(message);
            try { Log(message, level); }
            catch { }
        }

        // Stops every further exit order from this seat until NinjaTrader restarts. The
        // seat keeps reading InPosition, so the router never routes to it meanwhile.
        private void HaltExits(string reason)
        {
            lock (exitOrdersSync)
            {
                if (exitsHalted)
                    return;
                exitsHalted = true;
            }
            // LogLevel.Alert also raises NinjaTrader's alert pop-up.
            Report($"[{Core.Globals.Now}] [{EntrySignalName}] ⛔ EXITS HALTED: {reason}. No further exit orders "
                + "will be sent from this seat. Check the account at the broker now, flatten anything still "
                + "open there, then fully restart NinjaTrader. The seat stays blocked until then.", LogLevel.Alert);
            PublishStatus();
        }

        private bool ExceedsMaxGreenRun()
        {
            if (MaxGreenRun <= 0)
                return false;

            // Calculate.OnBarClose: [0] is the just-closed signal candle.
            // Include loaded history across windows, sessions and realtime startup.
            int greenRun = 0;
            for (int barsAgo = 0; barsAgo <= CurrentBar; barsAgo++)
            {
                if (Close[barsAgo] <= Open[barsAgo])
                    break;

                greenRun++;
                if (greenRun > MaxGreenRun)
                    return true;
            }
            return false;
        }

        private bool IsTradeWindow(DateTime time)
        {
            return GetWindowRiskReward(time) > 0;
        }

        private double GetWindowRiskReward(DateTime time)
        {
            return windowRiskRewards[time.Hour];
        }

        // MT5 checks the window when the bar after the signal candle opens. Inside a
        // session that is the signal bar's close, Time[0]. The session's last bar is
        // stamped with the session end (e.g. 00:00), but NinjaTrader only processes it on
        // the next session's first tick, and MT5 only sees it once that session opens - so
        // it belongs to the next session's opening-hour window, as in the MT5 backtests.
        private DateTime GetSignalWindowTime()
        {
            if (sessionIterator == null)
                return Time[0];

            sessionIterator.GetNextSession(Time[0], true);
            if (Time[0] < sessionIterator.ActualSessionEnd)
                return Time[0];

            // Excluding the end stamp moves past the session this bar closed.
            sessionIterator.GetNextSession(Time[0], false);
            DateTime nextSessionBegin = sessionIterator.ActualSessionBegin;
            return nextSessionBegin > Time[0] ? nextSessionBegin : Time[0];
        }

        // With Calculate.OnBarClose the signal bar is closed by the first tick of the next
        // bar, which realtime Bars already holds. NaN when that bar is not available.
        private double GetNextBarHigh()
        {
            int next = CurrentBar + 1;
            return Bars != null && Bars.Count > next ? Bars.GetHigh(next) : double.NaN;
        }

        // Cancels the working entry when its buy stop was not reached within
        // EntryExpiryBars bars after the signal that priced it. A reached stop is
        // left to the 25-minute entry timeout.
        private void CancelExpiredEntry()
        {
            if (EntryExpiryBars <= 0 || entryOrderBar < 0 || !IsActiveOrder(longOrder)
                || CurrentBar - entryOrderBar < EntryExpiryBars || longOrder.Filled > 0
                || longOrder.OrderState == OrderState.CancelPending
                || longOrder.OrderState == OrderState.CancelSubmitted)
                return;
            lock (exitOrdersSync)
                if (entryTriggeredAt != Core.Globals.MinDate)
                    return;

            Print($"[{Time[0]}] [{EntrySignalName}] ⏱ Entry from {entryOrderBarTime} not triggered within "
                + $"{EntryExpiryBars} bars → cancelling pending order @ {longOrder.StopPrice}");
            CancelOrder(longOrder);
        }

        private bool IsActiveOrder(Order order)
        {
            return order != null && IsActiveOrderState(order.OrderState);
        }

        /// <summary>
        /// NinjaTrader reports Unknown for an order it could not reconcile - typically a
        /// record left behind by a crashed session whose real order no longer exists at
        /// the broker. It is not evidence of live exposure, but it is not evidence of
        /// absence either, so it still blocks unless the operator acknowledges it.
        /// </summary>
        /// <summary>Stable identity for one broker order, used to acknowledge it specifically.</summary>
        private string OrphanKey(Order order)
        {
            if (order == null)
                return string.Empty;
            string id = order.OrderId;
            if (string.IsNullOrWhiteSpace(id))
                id = string.Format(CultureInfo.InvariantCulture, "{0}@{1:yyyyMMddHHmmss}x{2}",
                                   order.Name, order.Time, order.Quantity);
            return id.Trim();
        }

        /// <summary>
        /// Tells the operator when an acknowledged id no longer matches anything on the
        /// account. NinjaTrader drops these records once the session rolls or the broker
        /// reports a terminal state, so the setting is meant to be temporary - but nothing
        /// else would ever say so, and a list that is never pruned eventually hides which
        /// entries still matter.
        /// </summary>
        private void ReportStaleAcknowledgements(List<string> used)
        {
            if (string.IsNullOrWhiteSpace(AcknowledgeOrphanOrderIds))
                return;

            List<string> stale = new List<string>();
            foreach (string entry in AcknowledgeOrphanOrderIds.Split(';', ','))
            {
                string key = entry.Trim();
                if (key.Length == 0)
                    continue;
                bool matched = false;
                foreach (string u in used)
                {
                    if (string.Equals(u, key, StringComparison.OrdinalIgnoreCase))
                    {
                        matched = true;
                        break;
                    }
                }
                if (!matched)
                    stale.Add(key);
            }

            if (stale.Count == 0)
                return;

            Print($"[{EntrySignalName}] ✅ Acknowledged orphan id(s) no longer match any order on " +
                  $"{Account.Name}: {string.Join(", ", stale.ToArray())}. The record has cleared, so you " +
                  "can remove them from 'Acknowledged orphan order IDs'. Leaving them is harmless but " +
                  "they no longer do anything.");
        }

        private bool IsOrphanAcknowledged(Order order)
        {
            if (string.IsNullOrWhiteSpace(AcknowledgeOrphanOrderIds))
                return false;

            string key = OrphanKey(order);
            if (string.IsNullOrEmpty(key))
                return false;

            foreach (string entry in AcknowledgeOrphanOrderIds.Split(';', ','))
            {
                if (string.Equals(entry.Trim(), key, StringComparison.OrdinalIgnoreCase))
                    return true;
            }
            return false;
        }

        private bool IsAmbiguousOrderState(OrderState state)
        {
            return state == OrderState.Unknown;
        }

        private bool IsActiveOrderState(OrderState state)
        {
            return state == OrderState.Initialized ||
                   state == OrderState.TriggerPending ||
                   state == OrderState.Submitted ||
                   state == OrderState.Accepted ||
                   state == OrderState.AcceptedByRisk ||
                   state == OrderState.Working ||
                   state == OrderState.Suspended ||
                   state == OrderState.PartFilled ||
                   state == OrderState.ChangePending ||
                   state == OrderState.ChangeSubmitted ||
                   state == OrderState.CancelPending ||
                   state == OrderState.CancelSubmitted ||
                   state == OrderState.Unknown;
        }

        private void ClearEntrySetupBindings()
        {
            lock (entrySetupsSync)
            {
                entrySetupsByOrder.Clear();
                entrySetupsById.Clear();
                submittingEntrySetup = null;
            }
        }

        private void BeginEntrySetupSubmission(EntrySetup setup)
        {
            lock (entrySetupsSync)
            {
                submittingEntrySetup = setup;
                if (setup != null)
                {
                    recentEntrySetups.Add(setup);
                    while (recentEntrySetups.Count > 8)
                        recentEntrySetups.RemoveAt(0);
                }
            }
        }

        /// <summary>
        /// Picks the setup that actually belongs to this fill, identified primarily by the
        /// execution ORDER's reported price rather than by binding order or fill price.
        ///
        /// A buy stop-limit can fill at its limit or better, so the fill price itself may not
        /// equal the candle high. The order's reported limit/stop price identifies the setup
        /// while surviving the two races the binding cannot: a synchronous fill during
        /// submission (the binding has not been rewritten yet) and a re-price the broker
        /// never applied (the binding has been rewritten too early).
        ///
        /// If no candle matches the order price, the trade is NOT reconstructed from an
        /// unrelated candle - that would create a position with a stop and R:R target
        /// belonging to neither the original strategy nor the exported data. The caller
        /// falls through to the emergency market exit instead.
        /// </summary>
        private EntrySetup ResolveSetupForFill(Execution execution, string orderId, double fillPrice)
        {
            double halfTick = TickSize / 2.0;

            // Match on the ORDER's own price, not the fill price. A buy stop-limit fills
            // at its limit or BETTER, so a price-improved fill is several ticks below the
            // order price and would never match the candle that placed it. The working
            // order carries the latest re-priced value, which identifies the candle exactly.
            double orderPrice = 0.0;
            if (execution != null && execution.Order != null)
            {
                orderPrice = execution.Order.LimitPrice > 0
                    ? execution.Order.LimitPrice : execution.Order.StopPrice;
            }
            if (orderPrice <= 0)
                orderPrice = fillPrice;

            lock (entrySetupsSync)
            {
                // A submission in flight is the newest candle and may not be bound yet.
                if (submittingEntrySetup != null
                    && submittingEntrySetup.StopPrice < fillPrice
                    && Math.Abs(submittingEntrySetup.EntryPrice - orderPrice) < halfTick)
                    return submittingEntrySetup;

                for (int i = recentEntrySetups.Count - 1; i >= 0; i--)
                {
                    EntrySetup s = recentEntrySetups[i];
                    if (s.StopPrice < fillPrice && Math.Abs(s.EntryPrice - orderPrice) < halfTick)
                        return s;
                }
            }

            // No price match. Accept the bound setup only if it is self-consistent.
            EntrySetup bound = ResolveExecutionSetup(execution, orderId);
            if (bound != null && bound.StopPrice < fillPrice)
            {
                Print($"[{EntrySignalName}] ⚠️ no candle matches order price {orderPrice} " +
                      $"(fill {fillPrice}); using the bound {bound.SignalTime} setup " +
                      $"(stop {bound.StopPrice})");
                return bound;
            }

            Print($"[{EntrySignalName}] ⛔ cannot identify the candle behind order price {orderPrice} " +
                  $"(fill {fillPrice}); " +
                  "refusing to reconstruct the trade from an unrelated setup");
            return null;
        }

        private void EndEntrySetupSubmission(EntrySetup setup)
        {
            lock (entrySetupsSync)
            {
                if (ReferenceEquals(submittingEntrySetup, setup))
                    submittingEntrySetup = null;
            }
        }

        private EntrySetup BindEntryOrderSetup(Order order, EntrySetup explicitSetup)
        {
            if (order == null)
                return explicitSetup;

            lock (entrySetupsSync)
            {
                // An explicit setup ALWAYS wins. The managed API re-prices the same order
                // in place, so a later green candle replaces the entry price - and its stop
                // and R:R must replace the old ones with it. Keeping the first binding
                // (correct under the old cancel-and-resubmit design) would protect a fill
                // at the NEW price with the OLD candle's stop.
                EntrySetup setup = explicitSetup;

                if (setup == null
                    && !entrySetupsByOrder.TryGetValue(order, out setup)
                    && !string.IsNullOrWhiteSpace(order.OrderId))
                    entrySetupsById.TryGetValue(order.OrderId, out setup);

                if (setup == null)
                    setup = submittingEntrySetup;

                if (setup != null)
                {
                    entrySetupsByOrder[order] = setup;
                    if (!string.IsNullOrWhiteSpace(order.OrderId))
                        entrySetupsById[order.OrderId] = setup;
                }
                return setup;
            }
        }

        private EntrySetup ResolveExecutionSetup(Execution execution, string orderId)
        {
            lock (entrySetupsSync)
            {
                EntrySetup setup;
                if (execution != null && execution.Order != null
                    && entrySetupsByOrder.TryGetValue(execution.Order, out setup))
                    return setup;

                string id = !string.IsNullOrWhiteSpace(orderId) ? orderId
                    : execution == null ? null : execution.OrderId;
                if (!string.IsNullOrWhiteSpace(id) && entrySetupsById.TryGetValue(id, out setup))
                    return setup;

                return submittingEntrySetup;
            }
        }

        private void SubmitEntrySetup(EntrySetup setup, string context)
        {
            entryPrice = setup.EntryPrice;
            pendingStopPrice = setup.StopPrice;
            riskPerTrade = setup.Risk;
            pendingRiskReward = setup.RiskReward;
            ResetExitTracking();

            // Reserve exposure before crossing into the managed-order API. Callbacks can
            // be synchronous; null/ambiguous submission therefore remains quarantined.
            SetRouterStatus(SeatStatusGG.Pending);
            BeginEntrySetupSubmission(setup);
            try
            {
                Order submitted = EnterLongStopLimit(0, true, EntryQuantity,
                    entryPrice, entryPrice, EntrySignalName);
                if (submitted == null)
                {
                    PublishStatus();
                    Print($"[{setup.SignalTime}] [{EntrySignalName}] ⛔ {context} entry API returned no Order object");
                    Print($"[{setup.SignalTime}] [{EntrySignalName}]    NinjaTrader refused the managed entry. This persists for the rest of "
                        + "the session once it starts - most often after an entry order was cancelled outside the strategy. "
                        + "Restart THIS strategy instance (disable/enable the chart) to reset its managed entry tracking; the "
                        + "seat self-heals to Free but will keep failing until then.");
                }
                else
                {
                    BindEntryOrderSetup(submitted, setup);
                    entryOrderBarTime = setup.SignalTime;
                    entryOrderBar = CurrentBar;
                    // A synchronous fill/rejection callback may already have made the order
                    // terminal and cleared longOrder. Do not resurrect a terminal reference.
                    longOrder = IsActiveOrder(submitted) ? submitted : null;
                    Print($"[{setup.SignalTime}] [{EntrySignalName}] Submitted BUY STOP-LIMIT @ {entryPrice} ({context})");
                }
            }
            catch (Exception ex)
            {
                PublishStatus();
                Print($"[{setup.SignalTime}] [{EntrySignalName}] ⛔ {context} entry submission threw " +
                      $"{ex.GetType().Name}: {ex.Message}");
            }
            finally
            {
                EndEntrySetupSubmission(setup);
            }
        }

        private void TrackOrder(List<Order> orders, Order order)
        {
            if (order == null)
                return;

            lock (exitOrdersSync)
            {
                for (int i = 0; i < orders.Count; i++)
                {
                    if (orders[i] == order || orders[i].OrderId == order.OrderId)
                    {
                        orders[i] = order;
                        return;
                    }
                }

                orders.Add(order);
            }
        }

        private void CancelActiveOrders(List<Order> orders)
        {
            Order[] snapshot;
            lock (exitOrdersSync)
                snapshot = orders.ToArray();

            foreach (Order order in snapshot)
            {
                if (IsActiveOrder(order))
                    CancelOrder(order);
            }
        }

        private bool HasActiveExitOrders()
        {
            lock (exitOrdersSync)
            {
                foreach (Order order in stopOrders)
                    if (IsActiveOrder(order))
                        return true;
                foreach (Order order in takeProfitOrders)
                    if (IsActiveOrder(order))
                        return true;
                return IsStopFallbackActive() || IsActiveOrder(stopFallbackOrder);
            }
        }

        private bool HasTrackedExitState()
        {
            lock (exitOrdersSync)
                return takeProfitSubmitted || stopOrders.Count > 0 || takeProfitOrders.Count > 0;
        }

        private bool TryMarkTakeProfitSubmitted()
        {
            lock (exitOrdersSync)
            {
                if (takeProfitSubmitted)
                    return false;
                takeProfitSubmitted = true;
                return true;
            }
        }

        private void ClearTakeProfitSubmitted()
        {
            lock (exitOrdersSync)
                takeProfitSubmitted = false;
        }

        private void ResetExitTracking()
        {
            lock (exitOrdersSync)
            {
                ResetStopFallback();
                takeProfitSubmitted = false;
                stopOrders.Clear();
                takeProfitOrders.Clear();
            }
        }

        protected override void OnBarUpdate()
        {
            if (IsStopFallbackActive())
                return;
			if (State != State.Realtime)
			    return;

            CheckEntryTimeout();

            // Keep the registry current even on bars that produce no signal.
            PublishEquity();
            ApplySeatPause();
            TryReconcileStuckPending();
            PublishStatus();

            // End-of-session flattening is delegated entirely to NinjaTrader's built-in
            // handling (IsExitOnSessionCloseStrategy / ExitOnSessionCloseSeconds). The
            // strategy-level 23:57 cutoff has been removed.

            if (CurrentBar < BarsRequiredToTrade) return;
            if (State != State.Realtime) return;

			/// EXIT BLOCK
            // R:R target uses the value captured from the entry signal's time window
			if (Position.MarketPosition == MarketPosition.Long)
            {
                string accountDetail;
                if (AccountClosedOutsideStrategy(out accountDetail))
                {
                    // Not latched: a late account update must not block a healthy seat.
                    Print($"[{Time[0]}] [{EntrySignalName}] ⛔ No take-profit order: the position was closed "
                        + $"outside this strategy ({accountDetail}). Check the broker account, then fully "
                        + "restart NinjaTrader.");
                    return;
                }

                double targetPrice = Instrument.MasterInstrument.RoundToTickSize(entryPrice + (riskPerTrade * positionRiskReward));

				if (positionRiskReward > 0 && Close[0] >= targetPrice
                    && TryMarkTakeProfitSubmitted())
				{
					double exitLimitPrice = Instrument.MasterInstrument.RoundToTickSize(Close[0] + (ExitOffset * TickSize));

					Print($"[{Time[0]}] [{EntrySignalName}] {positionRiskReward}R reached: Bar Close={Close[0]}, Target={targetPrice}");
					Order targetOrder = ExitLongLimit(0, true, Position.Quantity,
                        exitLimitPrice, TakeProfitName, EntrySignalName);
                    if (targetOrder == null)
                    {
                        ClearTakeProfitSubmitted();
                        PublishStatus();
                        Print($"[{Time[0]}] [{EntrySignalName}] ⛔ take-profit API returned no Order object; will retry next bar");
                    }
                    else
                    {
                        TrackOrder(takeProfitOrders, targetOrder);
					    Print($"[{Time[0]}] [{EntrySignalName}] Limit order submitted @ {exitLimitPrice} (target={targetPrice}, offset={ExitOffset} ticks, signal={TakeProfitName})");
                    }
				}
				return;
			}

            if (Position.MarketPosition != MarketPosition.Flat)
                return;

            if (IsEntryTimeoutCancellationPending())
                return;

            // 🔹 TRADE WINDOW (ENTRY ONLY)
            if (HasTrackedExitState())
                ResetExitTracking();

            DateTime windowTime = GetSignalWindowTime();
            bool inWindow = IsTradeWindow(windowTime);

            if (inWindow != lastWindowState)
            {
                Print($"[{Time[0]}] [{EntrySignalName}] Trade window state changed -> {(inWindow ? "INSIDE" : "OUTSIDE")}");
                lastWindowState = inWindow;
            }

            if (!inWindow)
            {
                if (IsActiveOrder(longOrder))
                {
                    Print($"[{Time[0]}] [{EntrySignalName}] ⏱ Outside window → cancelling pending order @ {longOrder.StopPrice}");
                    CancelOrder(longOrder);
                }
                return;
            }

            // 🔹 Green candle logic
            bool renewedEntry = EvaluateEntryCandle(windowTime);

            // A red/doji bar supplies no replacement signal: keep the pending entry
            // and its router reservation, matching the standalone strategy and MT5.
            // Preserve cancellation for a rejected GREEN signal (green-run cap, invalid
            // R:R/risk, gap, or 30% MAE limit). Order callbacks release ownership after confirmation.
            if (Close[0] > Open[0] && !renewedEntry && IsActiveOrder(longOrder)
                && entryOrderBarTime != Core.Globals.MinDate && Time[0] > entryOrderBarTime)
            {
                Print($"[{Time[0]}] [{EntrySignalName}] ⏱ Entry from {entryOrderBarTime} invalidated "
                    + $"by rejected green signal → cancelling pending order @ {longOrder.StopPrice}");
                CancelOrder(longOrder);
            }
            else if (!renewedEntry)
            {
                CancelExpiredEntry();
            }
        }

        // Returns true only when this bar submitted or re-priced the entry order. Every
        // other path leaves it unrenewed; only a green signal triggers cancellation
        // in OnBarUpdate.
        private bool EvaluateEntryCandle(DateTime windowTime)
        {
            /// ENTRY BLOCK
            if (Close[0] <= Open[0])
                return false;

            // Reject before both repricing and router allocation. Returning false
            // lets OnBarUpdate cancel the pending entry through its rejected-green
            // signal path. Order callbacks retain ownership until cancellation/fill
            // is confirmed; do not release a Pending router seat here.
            if (ExceedsMaxGreenRun())
            {
                Print($"[{Time[0]}] [{EntrySignalName}] Green run exceeds MaxGreenRun={MaxGreenRun} - skipping entry");
                return false;
            }

            double candidateEntryPrice = High[0];
            double candidateStopPrice = Low[0];
            double candidateRisk = candidateEntryPrice - candidateStopPrice;
            if (windowTime != Time[0])
                Print($"[{Time[0]}] [{EntrySignalName}] Session-open signal: previous session's last candle "
                    + $"evaluated for the {windowTime:HH:mm} window");

            double candidateRiskReward = GetWindowRiskReward(windowTime);
            Print($"[{Time[0]}] [{EntrySignalName}] Window R:R={candidateRiskReward}");

            if (candidateRiskReward <= 0 || candidateRisk <= 0)
            {
                Print($"[{Time[0]}] [{EntrySignalName}] Invalid R:R or candle risk - skipping entry");
                return false;
            }

            Print($"[{Time[0]}] [{EntrySignalName}] 🟢 Green candle detected -> evaluating entry");
            Print($"[{Time[0]}] [{EntrySignalName}] Entry={candidateEntryPrice} SL={candidateStopPrice} Risk={candidateRisk}");

            double ask = GetCurrentAsk();
            // The bar after the signal has already started; its high is every trade
            // printed since. At a session open the ask can still be the previous
            // session's stale quote, but this bar's high is the new session's price.
            double nextBarHigh = GetNextBarHigh();

            if (ask >= candidateEntryPrice
                || (!double.IsNaN(nextBarHigh) && nextBarHigh >= candidateEntryPrice))
            {
                Print($"[{Time[0]}] [{EntrySignalName}] ⚠️ Gap above entry → skipping stop placement "
                    + $"(entry={candidateEntryPrice}, ask={ask}, next bar high={nextBarHigh})");
                return false;
            }

            double plannedLoss = candidateRisk * Instrument.MasterInstrument.PointValue * EntryQuantity;
            double maeLimit = GetMaeLimit();
            if (!(plannedLoss > 0 && plannedLoss <= maeLimit))
            {
                Print($"[{Time[0]}] [{EntrySignalName}] Skipped candle: planned loss {plannedLoss:F2} exceeds or cannot be compared to 30% MAE limit {maeLimit:F2}.");
                return false;
            }

            EntrySetup candidate = new EntrySetup(Time[0], candidateEntryPrice,
                candidateStopPrice, candidateRisk, candidateRiskReward);

            // Original behaviour: a new green candle re-prices the working entry IN PLACE via
            // the managed API, so an entry order is continuously live. This seat is already
            // carrying the signal, so re-pricing is a continuation, not a new copy, and does
            // not consume a router slot.
            if (IsActiveOrder(longOrder))
            {
                SubmitEntrySetup(candidate, "re-priced working entry");
                return true;
            }

            // === ROUTING GATE — every local disqualifier has now passed ===
            if (!MayEnter(plannedLoss))
                return false;

            SubmitEntrySetup(candidate, "new routed signal");
            return true;
        }

		/// STOP-LOSS ORDERS BLOCK
        protected override void OnExecutionUpdate(Execution execution, string executionId,
            double price, int quantity, MarketPosition marketPosition, string orderId, DateTime time)
        {
            RecordEntryTimeoutExecution(execution, quantity);
            RecordStopFallbackExecution(execution, quantity);
            if (IsStopFallbackActive())
                return;
            if (execution != null && execution.Name == EntrySignalName && quantity > 0)
            {
                // The candle behind this fill is identified by price. A null result means it
                // could not be identified at all; do NOT fall back to the shared pending
                // fields, which hold the newest candle and would attach a stop and R:R target
                // belonging to a different trade.
                EntrySetup fillSetup = ResolveSetupForFill(execution, orderId, price);

                lock (routerStatusSync)
                    strategyPositionFlat = false;
                SetRouterStatus(SeatStatusGG.InPosition);
                ClearTakeProfitSubmitted();

                if (fillSetup == null)
                {
                    Print($"[{time}] [{EntrySignalName}] ⛔ filled at {price} with no identifiable " +
                          "setup; submitting emergency market exit");
                    ExitLong(EmergencyExitName, EntrySignalName);
                    longOrder = null;
                    return;
                }

                double fillStopPrice = fillSetup.StopPrice;
                double fillRiskReward = fillSetup.RiskReward;
                pendingStopPrice = fillStopPrice;
                pendingRiskReward = fillRiskReward;

                if (quantity > 0 && fillRiskReward > 0)
                    positionRiskReward = fillRiskReward;

                if (quantity > 0 && fillStopPrice > 0)
                {
                    entryPrice = price;

                    if (fillStopPrice > 0)
                    {
                        riskPerTrade = entryPrice - fillStopPrice;

                        if (riskPerTrade <= 0)
                        {
                            Print($"[{time}] [{EntrySignalName}] ⛔ filled at {entryPrice} with invalid stop " +
                                  $"{fillStopPrice}; submitting emergency market exit");
                            ExitLong(EmergencyExitName, EntrySignalName);
                            longOrder = null;
                            return;
                        }

                        // Preserve the initial zero-band stop-limit; the independent timer
                        // switches any remaining position to a market exit after 60 seconds.
                        double limitPrice = fillStopPrice;

                        Print($"[{time}] [{EntrySignalName}] 🚀 Entry FILLED at {entryPrice} - Submitting STOP-LIMIT immediately");
                        Print($"[{time}] [{EntrySignalName}]    Stop={fillStopPrice}, Limit={limitPrice}, Risk={riskPerTrade}");

						Order protectiveOrder = ExitLongStopLimit(0, true, quantity,
                            limitPrice, fillStopPrice, StopLossSignalName, EntrySignalName);
                        if (protectiveOrder == null)
                        {
                            PublishStatus();
                            Print($"[{time}] [{EntrySignalName}] ⛔ protective-stop API returned no Order object; " +
                                  "submitting emergency market exit");
                            ExitLong(EmergencyExitName, EntrySignalName);
                            longOrder = null;
                            return;
                        }
                        TrackOrder(stopOrders, protectiveOrder);
                    }
                }

                // Startup validation currently enforces quantity=1, so any execution completes
                // the entry. Multi-contract partial-fill handling is intentionally interlocked.
                longOrder = null;
            }
            else
            {
                PublishStatus();
            }
        }

        protected override void OnPositionUpdate(Position position, double averagePrice,
            int quantity, MarketPosition marketPosition)
        {
            lock (routerStatusSync)
            {
                strategyPositionFlat = marketPosition == MarketPosition.Flat;

                if (!strategyPositionFlat || !IsFlatEverywhere())
                {
                    routerSeatStatus = SeatStatusGG.InPosition;
                }
                else if (routerSeatStatus != SeatStatusGG.Pending)
                {
                    // Account state may lag this strategy callback for some providers.
                    // Keep InPosition until account truth also reports flat; a later
                    // heartbeat then performs the conservative downgrade to Free.
                    routerSeatStatus = HasActiveExitOrders()
                        || (PositionAccount != null
                            && PositionAccount.MarketPosition != MarketPosition.Flat)
                        ? SeatStatusGG.InPosition : SeatStatusGG.Free;
                }

                PublishStatusLocked();
            }
        }

        // Exchange price limits reject a protective sell stop-limit whose limit price
        // lies beyond them ("price crossed low limit"), leaving the position with no
        // stop: observed 2026-11-06 on two live seats. A stop-market has no limit price
        // and was accepted, so the stop is re-sent as one at the same stop price. If
        // that is rejected too the position is exited at market, and if the market exit
        // fails the seat's exits halt with an operator alert. Each rejection is handled
        // once.
        private readonly HashSet<Order> handledProtectiveRejections = new HashSet<Order>();

        // A buy stop must sit above the last trade. When the market reaches the entry
        // level in the instant between the bar-close check and the order's arrival, the
        // broker rejects it ("buy order stop price must be above trade price"; observed
        // 2026-11-13). The signal is skipped, with no retry: a buy limit placed after the
        // market has passed the level tested worse than skipping (MT5_Redgreen_tester
        // docs/baseline/entry-rescue). Seat status was already released by
        // ApplyEntryOrderStatus.
        private void HandleEntryRejection(Order order, string nativeError)
        {
            lock (exitOrdersSync)
                if (entryTimeoutOrder == order)
                    ResetEntryTimeoutTracking();
            if (ReferenceEquals(longOrder, order))
                longOrder = null;
            bool pastLevel = nativeError != null
                && nativeError.IndexOf("trade price", StringComparison.OrdinalIgnoreCase) >= 0;
            Report($"[{Core.Globals.Now}] [{EntrySignalName}] ⚠️ Entry @ {order.StopPrice} rejected by the broker"
                + (pastLevel ? ": the market traded at or above the entry level before the order arrived" : "")
                + $" (broker: '{nativeError}'). Signal skipped, no retry.", LogLevel.Warning);
        }

        private void HandleProtectiveRejection(Order order)
        {
            if (order == null || IsStopFallbackActive())
                return;
            lock (exitOrdersSync)
            {
                if (exitsHalted || !handledProtectiveRejections.Add(order))
                    return;
            }
            if (Position.MarketPosition != MarketPosition.Long || Position.Quantity <= 0)
                return;
            string accountDetail;
            if (AccountClosedOutsideStrategy(out accountDetail))
                return;                          // nothing left to protect
            int quantity = Position.Quantity;
            DateTime now = Core.Globals.Now;

            if (order.Name == StopMarketName || order.Name == StopRejectExitName)
            {
                if (order.Name == StopRejectExitName)
                {
                    HaltExits("the protective stop and the market exit were both rejected; the position "
                        + "may have no stop");
                    return;
                }
                Report($"[{now}] [{EntrySignalName}] ⚠️ Protective stop-market @ {order.StopPrice} rejected too; "
                    + "exiting at market", LogLevel.Warning);
            }
            else if (order.Name == StopLossSignalName && order.StopPrice > 0)
            {
                Report($"[{now}] [{EntrySignalName}] ⚠️ Protective stop-limit @ {order.StopPrice} rejected; "
                    + "re-sending it as a stop-market at the same price", LogLevel.Warning);
                Order replacement = ExitLongStopMarket(0, true, quantity, order.StopPrice,
                    StopMarketName, EntrySignalName);
                if (replacement != null)
                {
                    TrackOrder(stopOrders, replacement);
                    return;
                }
                Report($"[{now}] [{EntrySignalName}] ⚠️ Stop-market API returned no order; exiting at market",
                    LogLevel.Warning);
            }
            else
                return;

            Order exit = ExitLong(0, quantity, StopRejectExitName, EntrySignalName);
            if (exit == null)
                HaltExits("the protective stop was rejected and the market exit returned no order; the "
                    + "position may have no stop");
        }

        protected override void OnOrderUpdate(Order order, double limitPrice, double stopPrice,
            int quantity, int filled, double averageFillPrice, OrderState orderState,
            DateTime time, ErrorCode error, string nativeError)
        {
            if (order == null)
                return;

            if (error != ErrorCode.NoError || orderState == OrderState.Rejected)
            {
                // Logged only. RealtimeErrorHandling.IgnoreAllErrors matches the original
                // strategy, and no in-session error disarms this seat.
                Print($"[{time}] [{EntrySignalName}] ⛔ ORDER ERROR name={order.Name} state={orderState} " +
                      $"error={error} broker='{nativeError}'");
            }

            // Only track orders that belong to this instance
            if (order.Name == EntrySignalName)
            {
                TrackEntryTimeoutOrder(order, orderState, filled, quantity);
                lock (exitOrdersSync)
                    stopFallbackEntryOrder = order;
                BindEntryOrderSetup(order, null);
                longOrder = order;
                ApplyEntryOrderStatus(orderState);
                if (orderState == OrderState.Rejected)
                    HandleEntryRejection(order, nativeError);
            }
            else if (order.Name == StopLossSignalName || order.Name == StopMarketName)
            {
                TrackOrder(stopOrders, order);

                // A partial fill also confirms triggering if the price tick was missed.
                if (filled > 0 && filled < quantity)
                {
                    lock (exitOrdersSync)
                        if (stopTriggeredAt == Core.Globals.MinDate)
                            stopTriggeredAt = Core.Globals.Now;
                }

                if (orderState == OrderState.Filled)
                    CancelActiveOrders(takeProfitOrders);
            }
            else if (order.Name == TakeProfitName)
            {
                TrackOrder(takeProfitOrders, order);

                if (orderState == OrderState.Cancelled || orderState == OrderState.Rejected)
                    ClearTakeProfitSubmitted();

                if (orderState == OrderState.Filled)
                    CancelActiveOrders(stopOrders);
            }
            else if (order.Name == StopFallbackName)
            {
                lock (exitOrdersSync)
                    stopFallbackOrder = order;
                if (error != ErrorCode.NoError || orderState == OrderState.Rejected)
                    Print($"[{time}] [{EntrySignalName}] Stop timeout market order error: {error} {nativeError}");
            }
            else if (order.Name == StopRejectExitName)
            {
                if (orderState == OrderState.Filled)
                    CancelActiveOrders(takeProfitOrders);
            }

            if (orderState == OrderState.Rejected && (order.Name == StopLossSignalName
                || order.Name == StopMarketName || order.Name == StopRejectExitName))
                HandleProtectiveRejection(order);

            if (order.Name == StopLossSignalName || order.Name == StopMarketName
                || order.Name == StopRejectExitName || order.Name == TakeProfitName)
                RefreshFlatRouterStatus();
            else if (order.Name != EntrySignalName)
                PublishStatus();
        }
    }
}
