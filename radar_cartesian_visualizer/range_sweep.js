/* Keep the live sweep separate from the operator's frozen display. */
class RangeSweep {
  constructor() {
    this.seconds = 15;
    this.live = {series: null, index: -1, columns: []};
    this.frozen = null;
  }

  get visible() {
    return this.frozen || this.live;
  }

  setPaused(paused) {
    if (paused && !this.frozen) {
      this.frozen = {...this.live, columns: [...this.live.columns]};
    } else if (!paused) {
      this.frozen = null;
    }
  }

  push(column) {
    const index = Math.floor(column.time_s / this.seconds);
    if (this.live.series !== column.series || this.live.index !== index) {
      this.live = {series: column.series, index, columns: []};
    }
    this.live.columns.push({...column, x: column.time_s - index * this.seconds});
  }
}

if (typeof module !== 'undefined') module.exports = {RangeSweep};
