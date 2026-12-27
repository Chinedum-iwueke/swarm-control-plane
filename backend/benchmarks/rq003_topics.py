"""Frozen OHLCV questions | rival query | discriminating query. No retained pilot topic."""

from app.contracts.discovery_reasoning import PROGRAMS


TOPICS = {
    "literature": """
Does attention to conspicuous turnover delay incorporation of price changes?|turnover disagreement beliefs|abnormal turnover subsequent drift
Do investors underreact to a sequence of small same-sign returns?|serial dependence order splitting|gradual information diffusion cumulative returns
Does loss aversion produce asymmetric rebounds around the previous daily close?|mechanical reversal bid ask|reference dependent returns placebo reference
Does disagreement amplify price corrections after rallies with falling volume?|liquidity withdrawal momentum|divergence trading volume reversal
Can selective attention to leading assets delay responses in laggards?|common factor asynchronous prices|information diffusion lead lag portfolios
Does herding predict delayed unwind after unusually synchronized buying proxies?|market wide information shock|return clustering subsequent dispersion
Do salience effects differ for identical gains preceded by quiet versus turbulent prices?|volatility scaling returns|salience contextual contrast returns
Does recent drawdown depth change response to an otherwise typical positive bar?|conditional volatility leverage effect|drawdown recovery matched volatility
Can recency weighting amplify response to a late rather than early gain within a day?|closing liquidity imbalance|return path dependence timing
Does ambiguity after alternating large gains and losses suppress subsequent turnover?|inventory risk trading volume|disagreement uncertainty subsequent participation
""",
    "external": """
Does turnover rise around standard eight-hour settlement boundaries relative to adjacent hours?|intraday market activity cycles|settlement time placebo windows
Do month-end returns reverse at the start of the next month?|month end liquidity effects|turn of month return reversal
Does quarter end exhibit extra cross-asset synchronization beyond ordinary month ends?|calendar seasonality correlation|quarter end portfolio rebalancing
Is Monday price discovery concentrated after Sunday volume droughts?|weekday activity persistence|weekend thin trading price discovery
Do UTC midnight reporting boundaries concentrate price extremes?|round hour volatility|daily closing price manipulation
Does Friday evening deleveraging leave predictable cross-sectional reversals on Saturday?|weekend thin liquidity|day of week reversal
Does the first UTC trading hour of a week transmit shocks faster between assets?|liquidity common shocks|weekly open price leadership
Do half-day clock boundaries show excess turnover clustering after controlling for hourly patterns?|scheduled intraday trading|periodic algorithmic execution volume
Does the last day of a quarter show unusually weak persistence of large relative moves?|tax calendar seasonal returns|quarterly window dressing price pressure
Does activity around the fifteenth of the month predict persistent buying proxies?|calendar effect data snooping|payday investment flows returns
""",
    "statistical": """
Do runs of unusually narrow ranges predict discontinuous range expansion?|volatility clustering duration|range compression breakout hazard
Do signs of high-volume returns exhibit longer dependence than low-volume signs?|bid ask bounce|conditional runs test trading volume
Does a volatility forecast improve when return magnitude is replaced by intrabar close location?|range estimator efficiency|close location volatility forecast
Do unusually long intervals since a new low predict failure of the next rebound?|trend persistence duration|first passage time price reversal
Are clustered zero-return bars followed by unusually large catch-up returns?|stale quotes recording errors|infrequent trading delayed adjustment
Does the entropy of return signs predict trend termination beyond trailing return?|finite sample entropy bias|permutation entropy surrogate financial series
Do alternating expansions and contractions in volume predict range instability?|seasonal volume variation|volume innovations conditional heteroskedasticity
Are bursts of extreme high-low asymmetry followed by directional continuation?|price discreteness noise|candlestick asymmetry predictive tests
Do squared cross-asset residuals anticipate the direction of subsequent correlation changes?|factor misspecification volatility|dynamic conditional correlation residual diagnostics
Does local nonstationarity in the return mean predict forecast breakdown?|multiple change point selection|rolling structural break forecast evaluation
""",
    "market_microstructure": """
Does repeated rejection of a recent price maximum predict diminishing price response to volume?|tick size price clustering|resistance price levels volume response
Do large close-to-next-open gaps revert faster on thinly traded instruments?|missing bars stale prices|nonsynchronous trading return reversal
Does a burst of trading with almost no price movement precede unusually persistent returns?|offsetting uninformed trades|volume absorption information trading
Does the fraction of volume in positive bars predict temporary pressure beyond net returns?|mechanical signed volume bias|trade imbalance temporary price pressure
Do pairs of wide bars closing near opposite extremes predict a reduction in trading activity?|volatility mean reversion|inventory imbalance liquidity provision
Does volume migrate to peers after a large asset-specific price dislocation?|common attention shock|liquidity substitution trading venues
Does price response decay differently for fragmented versus concentrated turnover bursts?|volume duration autocorrelation|order splitting price response decay
Does high volume near the low of a bar predict continuation beyond the close location alone?|forced liquidation price pressure|volume conditioned downside reversal
Can intrabar range per unit of turnover forecast the size of later open-close gaps?|price level scaling|illiquidity gap risk
Does repeated testing of a price floor reduce rebound size at comparable turnover?|trend exhaustion technical levels|support level liquidity depletion
""",
    "structural_relative_value": """
Do smaller turnover assets catch up after a leader moves without peer confirmation?|stale prices lead lag|turnover sorted delayed response
Do two assets with similar market exposures diverge predictably after their turnover ratio changes?|time varying beta instability|relative volume residual spread
Does disagreement between equal-weight and turnover-weight returns forecast relative performance?|large asset concentration|index weighting breadth divergence
Is residual reversal stronger for assets with similar hour-of-day liquidity profiles?|common intraday seasonality|matched liquidity pairs residual reversal
Does convergence after an isolated peer drawdown depend on how many peers confirm it?|market breadth trend|peer confirmation relative returns
Does a rolling principal component residual predict returns better than a simple market residual?|factor estimation error|principal component statistical arbitrage
Do leader-laggard relationships reverse when historical turnover ranks invert?|common news arrival|price discovery leadership volume changes
Does cross-sectional crowding in positive residual returns predict a catch-down of leaders?|factor momentum exposure|residual return skewness reversal
Does a pair spread close through the cheaper or more expensive asset after a shock?|asymmetric short constraints|error correction price adjustment asymmetry
Do assets sharing recent downside extremes show delayed upside transmission?|tail dependence common exposure|asymmetric cross autocorrelation
""",
    "regime_portfolio": """
Does concentration of market turnover predict larger future losses of equal-weight portfolios?|market volatility concentration|liquidity concentration portfolio drawdown
Does a volatility targeting rule lag too far after abrupt volatility declines?|trend reversal risk|volatility managed portfolios recovery
Do high turnover constituents retain diversification value during long low-activity periods?|illiquid stale returns|liquidity sorted portfolio dependence
Can recent recovery speed distinguish transient drawdowns from persistent portfolio losses?|drawdown depth momentum|time underwater portfolio risk
Does an increase in the leading eigenvalue precede joint downside exceedances?|rolling covariance estimation error|systemic risk eigenvalue concentration
Do low-volatility rankings fail after broad market rebounds?|beta exposure rebound|low volatility strategy crash recovery
Does market breadth improve de-risking over a return-only drawdown trigger?|market trend timing|advance decline breadth risk management
Can a volatility-weighted basket reduce tail exposure after a sharp change in market leadership?|weight turnover costs|dynamic weighting portfolio tail risk
Does persistent dispersion of trading activity predict breakdown of minimum variance weights?|short sample covariance instability|liquidity heterogeneity covariance forecasting
Does rotation between positive and negative market breadth predict excess portfolio turnover costs?|trend following whipsaw|breadth reversals transaction costs
""",
}


def cohort():
    rows = {}
    for group, program in enumerate(PROGRAMS):
        for i, line in enumerate(TOPICS[program].strip().splitlines()):
            question, rival, test = line.split("|")
            rows[f"P{group+1}-{i+1:02}"] = dict(
                program=program, question=question, rival=rival, discriminator=test
            )
    return rows
