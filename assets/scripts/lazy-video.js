// Videos marked <video class="lazy-video" data-src="..."> only start
// downloading when they scroll near the viewport, and pause when off-screen,
// so a page full of autoplaying clips doesn't fetch them all at once.
document.addEventListener('DOMContentLoaded', function () {
  var videos = document.querySelectorAll('video.lazy-video');
  if (!videos.length) return;

  function start(v) {
    if (!v.getAttribute('src')) v.src = v.dataset.src;
    v.play().catch(function () {});
  }

  if (!('IntersectionObserver' in window)) {
    videos.forEach(start);
    return;
  }

  var observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (entry.isIntersecting) start(entry.target);
      else entry.target.pause();
    });
  }, { rootMargin: '200px 0px', threshold: 0.1 });

  videos.forEach(function (v) { observer.observe(v); });
});
