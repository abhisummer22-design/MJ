import "@testing-library/jest-dom";

// Mock scrollIntoView in jsdom
window.HTMLElement.prototype.scrollIntoView = function () {};
